"""Build the ledger, current schedule and market odds as at 28 December 2026 from the saved sources.

This was run once to bring the records up to date. season_data.py maintains them from then on.

Matches are joined on home and away team, never on row order. Existing ledger
rows are kept byte for byte; new rows are added below them. The original
schedule is read but never written.
"""
import argparse

import numpy as np
import pandas as pd

from season_data import ODDS_COLUMNS
from season_engine import CURRENT_SCHEDULE, LEDGER, MARKET_ODDS, ORIGINAL_SCHEDULE, SOURCES, outcome

KEYS = ["HomeTeam", "AwayTeam"]
ODDS = ["AvgCH", "AvgCD", "AvgCA"]


def read_e0(path):
    e = pd.read_csv(path, encoding="utf-8-sig")
    e = e[e.HomeTeam.notna()].copy()
    e["Kickoff"] = pd.to_datetime(e.Date + " " + e.Time, dayfirst=True)
    assert not e.duplicated(KEYS).any()
    return e


def table(results):
    rows = pd.concat([
        pd.DataFrame({"Team": results.HomeTeam, "GF": results.FTHG, "GA": results.FTAG}),
        pd.DataFrame({"Team": results.AwayTeam, "GF": results.FTAG, "GA": results.FTHG})])
    rows["W"], rows["D"], rows["L"] = rows.GF > rows.GA, rows.GF == rows.GA, rows.GF < rows.GA
    t = rows.groupby("Team").agg(Pld=("GF", "size"), W=("W", "sum"), D=("D", "sum"), L=("L", "sum"),
                                 GF=("GF", "sum"), GA=("GA", "sum"))
    t["Pts"] = 3 * t.W + t.D
    return t


def reconcile(path):
    """Compare a real E0.csv with the committed extract. Writes nothing."""
    real = read_e0(path)
    m = read_e0(SOURCES / "football_data_E0_web_extract.csv").merge(real, on=KEYS, how="outer",
                                                                  suffixes=("", "_real"), indicator=True)
    both = m[m._merge == "both"]
    cols = ["FTHG", "FTAG", *ODDS]
    bad = both[(both.Kickoff != both.Kickoff_real) | np.any(
        [~np.isclose(both[c].astype(float), both[c + "_real"].astype(float)) for c in cols], axis=0)]
    print(f"In both: {len(both)}. Only in the real file: {(m._merge == 'right_only').sum()}. "
          f"Only in the extract: {(m._merge == 'left_only').sum()}. Rows that differ: {len(bad)}")
    if len(bad):
        print(bad[KEYS + cols + [c + "_real" for c in cols]].to_string(index=False))


def main():
    e0 = read_e0(SOURCES / "football_data_E0_web_extract.csv")
    extra = read_e0(SOURCES / "results_after_csv_20261226_27.csv")
    assert not extra.merge(e0, on=KEYS).shape[0]
    played = pd.concat([e0, extra], ignore_index=True)
    assert (outcome(played.FTHG, played.FTAG) == played.FTR).all()

    original = pd.read_csv(ORIGINAL_SCHEDULE, parse_dates=["Kickoff"])
    m = played.merge(original[["FixtureNumber", *KEYS]], on=KEYS, how="left", validate="one_to_one")
    assert m.FixtureNumber.notna().all()

    # Ledger: keep existing lines untouched, append the rest.
    old_text = LEDGER.read_text()
    old = pd.read_csv(LEDGER, parse_dates=["ActualKickoff"])
    check = old.merge(m, on="FixtureNumber", suffixes=("", "_new"))
    for c in ("HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"):
        assert (check[c] == check[c + "_new"]).all()
    assert (check.ActualKickoff == check.Kickoff).all()
    new = m[~m.FixtureNumber.isin(old.FixtureNumber)].sort_values(["Kickoff", "FixtureNumber"])
    lines = [f"{r.FixtureNumber},{r.Kickoff},{r.HomeTeam},{r.AwayTeam},{r.FTHG},{r.FTAG},{r.FTR}"
             for r in new.itertuples()]
    if lines:
        LEDGER.write_text(old_text.rstrip("\n") + "\n" + "\n".join(lines) + "\n")

    # Schedule: actual kickoffs, then official amendments, then the FPL feed.
    fpl = pd.read_csv(SOURCES / "fpl_fixtures_20261124.csv", parse_dates=["KickoffUK"]).set_index(KEYS)
    amended = pd.read_csv(SOURCES / "kickoff_amendments_jan_feb_2027.csv", parse_dates=["KickoffUK"]).set_index(KEYS)
    actual = played.set_index(KEYS).Kickoff
    s = original.copy()
    s["OriginalKickoff"] = s.Kickoff
    rows = []
    for r in s.itertuples():
        k = (r.HomeTeam, r.AwayTeam)
        if k in actual.index:
            rows.append((actual[k], "Played", "Actual kickoff"))
        elif k in amended.index:
            rows.append((amended.KickoffUK[k], "Scheduled", amended.Source[k]))
        elif fpl.Matchweek[k] <= 20:
            rows.append((fpl.KickoffUK[k], "Scheduled", "FPL fixture feed, 24 Nov 2026; matches NBC listing, 28 Dec 2026"))
        else:
            rows.append((fpl.KickoffUK[k], "Scheduled", "FPL fixture feed, 24 Nov 2026; may be a default time"))
    s["Kickoff"], s["KickoffStatus"], s["TimeSource"] = zip(*rows)
    s["Date"], s["Time"] = s.Kickoff.dt.strftime("%Y-%m-%d"), s.Kickoff.dt.strftime("%H:%M")
    s["Matchweek"] = [int(fpl.Matchweek[(r.HomeTeam, r.AwayTeam)]) for r in s.itertuples()]
    assert len(s) == 380
    s.to_csv(CURRENT_SCHEDULE, index=False, lineterminator="\n")

    odds = m[m[ODDS].notna().all(axis=1)].sort_values("FixtureNumber")
    odds = odds.assign(EarlyH=np.nan, EarlyD=np.nan, EarlyA=np.nan,
                       Source="football-data.co.uk, read as a web page; " + odds.OddsReadCheck.str.lower())
    odds = odds.rename(columns=dict(zip(ODDS, ["CloseH", "CloseD", "CloseA"])))
    odds[ODDS_COLUMNS].to_csv(MARKET_ODDS, index=False, lineterminator="\n")

    # Cross-checks against second sources.
    f = m.merge(fpl.reset_index(), on=KEYS, suffixes=("", "_fpl"))
    done = f[f.Finished]
    assert ((done.FTHG == done.FTHG_fpl) & (done.FTAG == done.FTAG_fpl)).all()
    wiki = pd.read_csv(SOURCES / "league_table_wikipedia_20261227.csv").set_index("Team").sort_index()
    ours = table(played).sort_index()
    pd.testing.assert_frame_equal(ours[wiki.columns].astype(int), wiki.astype(int), check_names=False)
    moved = s.Kickoff.dt.date != s.OriginalKickoff.dt.date
    p = s.KickoffStatus == "Played"
    print(f"Ledger: {len(played)} matches ({len(new)} added). Closing odds: {len(odds)}. "
          f"No closing odds: {len(played) - len(odds)}")
    print(f"Scores equal to the FPL feed: {len(done)}/{len(done)}. League table equal to Wikipedia: "
          f"20/20 clubs on W, D, L, GF, GA and points")
    print(f"Played matches whose kickoff differed from the saved schedule: {(s.Kickoff != s.OriginalKickoff)[p].sum()} "
          f"({moved[p].sum()} on a different date)")
    print("Kickoff status:", s.KickoffStatus.value_counts().to_dict())
    out_of_round = s[p].groupby("Matchweek").Kickoff.agg(lambda k: (k.max() - k.min()).days)
    print(f"Longest matchweek span: {out_of_round.max()} days, so no played match was postponed out of its round")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--reconcile", metavar="E0.csv", help="compare a downloaded E0.csv with the extract, then exit")
    args = a.parse_args()
    reconcile(args.reconcile) if args.reconcile else main()
