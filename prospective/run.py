"""Prospective pipeline for the frozen 2026-27 reference model.

    python prospective/run.py update      schedule and results
    python prospective/run.py predict     forecast fixtures kicking off in the next 48 hours
    python prospective/run.py odds        record current prices with a timestamp
    python prospective/run.py closing     closing odds for live forecasts, once the source has them
    python prospective/run.py evaluate    score live forecasts whose results are known
    python prospective/run.py weekly      write this week's research update
    python prospective/run.py check       test the live feeds without writing anything
    python prospective/run.py status      gaps, failures and chain heads
    python prospective/run.py verify [--against GIT_REV]
    python prospective/run.py import-existing   one-off import of forecasts saved before this system existed
"""
import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "src")]
from ledger import KINDS, Ledger, LedgerError, append_only  # noqa: E402
from season_engine import LEDGER as RESULTS, ORIGINAL_SCHEDULE, PRODUCTION, PROBS, FrozenModel, load_results, make_engine, outcome  # noqa: E402

FPL = "https://fantasy.premierleague.com/api/"
FD_FIXTURES = "https://www.football-data.co.uk/fixtures.csv"
FD_RESULTS = "https://www.football-data.co.uk/mmz4281/2627/E0.csv"
SCHEDULE, CORRECTIONS, CLOSING = HERE / "schedule_latest.csv", HERE / "result_corrections.csv", HERE / "closing_odds.csv"
EARLIER_CLOSING, UPDATES = ROOT / "data/raw/premier_league_closing_odds_2026_27.csv", ROOT / "docs/weekly_updates"
AVG = ["AvgCH", "AvgCD", "AvgCA"]
NAMES = {"Coventry City": "Coventry", "Hull City": "Hull", "Ipswich Town": "Ipswich", "Man Utd": "Man United", "Spurs": "Tottenham"}
APP = ROOT / "outputs/forecasts/2026_27/current_live_forecasts.csv"
UK, SETTLED = "Europe/London", pd.Timedelta(minutes=150)


def registry() -> dict:
    r = json.loads((HERE / "registry.json").read_text())["reference"]
    actual = hashlib.sha256((ROOT / r["artefact"]).read_bytes()).hexdigest()
    if actual != r["sha256"]:
        raise LedgerError("The reference model file has changed. Register a new model instead")
    return r


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pl-probability-engine"}), timeout=60) as x:
        return x.read()


def read_fpl(fixtures: list, teams: list) -> pd.DataFrame:
    names = {t["id"]: NAMES.get(t["name"], t["name"]) for t in teams}
    base = pd.read_csv(ORIGINAL_SCHEDULE)[["FixtureNumber", "HomeTeam", "AwayTeam", "OfficialHomeTeam", "OfficialAwayTeam"]]
    f = pd.DataFrame([{"HomeTeam": names[x["team_h"]], "AwayTeam": names[x["team_a"]], "KickoffUTC": x["kickoff_time"], "Finished": bool(x["finished"]),
                       "FTHG": x["team_h_score"], "FTAG": x["team_a_score"]} for x in fixtures])
    s = base.merge(f, on=["HomeTeam", "AwayTeam"], how="left", validate="one_to_one")
    if s.Finished.isna().any():
        raise LedgerError("Some fixtures are missing from the feed. Check team names")
    s["KickoffUTC"] = pd.to_datetime(s.KickoffUTC, utc=True)
    return s


def update(schedule: pd.DataFrame, now: datetime, results_path: Path = RESULTS) -> int:
    """Append settled results. A changed past score is logged and stops the run; it is never overwritten."""
    schedule.to_csv(SCHEDULE, index=False, lineterminator="\n")
    old = pd.read_csv(results_path).set_index("FixtureNumber")
    done = schedule[schedule.Finished & (schedule.KickoffUTC <= pd.Timestamp(now) - SETTLED)]
    added, clash = [], []
    for r in done.itertuples():
        if r.FixtureNumber in old.index:
            o = old.loc[r.FixtureNumber]
            if (int(o.FTHG), int(o.FTAG)) != (int(r.FTHG), int(r.FTAG)):
                clash.append([now.isoformat(), r.FixtureNumber, f"{o.FTHG}-{o.FTAG}", f"{int(r.FTHG)}-{int(r.FTAG)}"])
        else:
            ko = r.KickoffUTC.tz_convert(UK).tz_localize(None)
            added.append(f"{r.FixtureNumber},{ko},{r.HomeTeam},{r.AwayTeam},{int(r.FTHG)},{int(r.FTAG)},{outcome([r.FTHG], [r.FTAG])[0]}")
    if clash:
        with CORRECTIONS.open("a", newline="\n") as f:
            csv.writer(f).writerows(clash)
        raise LedgerError(f"The source now disagrees with {len(clash)} recorded results. See {CORRECTIONS.name}")
    if added:
        results_path.write_text(results_path.read_text().rstrip("\n") + "\n" + "\n".join(added) + "\n")
    return len(added)


def predict(now: datetime, hours: int = 48, folder: Path | None = None, results: pd.DataFrame | None = None) -> list:
    reg, model = registry(), FrozenModel()
    results = load_results() if results is None else results
    now_uk = pd.Timestamp(now).tz_convert(UK).tz_localize(None)
    known = results[results.ActualKickoff <= now_uk - SETTLED]
    engine = make_engine(known)
    s = pd.read_csv(SCHEDULE); s["KickoffUTC"] = pd.to_datetime(s.KickoffUTC, utc=True)
    overdue = s[~s.FixtureNumber.isin(known.FixtureNumber) & (s.KickoffUTC <= pd.Timestamp(now) - SETTLED)]
    if len(overdue):
        print(f"WARNING: no result yet for fixtures {overdue.FixtureNumber.tolist()}. Forecasts for those clubs are held back")
    held = set(overdue.HomeTeam) | set(overdue.AwayTeam)
    book = Ledger("live", folder) if folder else Ledger("live")
    have = {(r["fixture"], r["model_id"]) for r in book.read()}
    out = []
    due = s[(s.KickoffUTC > pd.Timestamp(now)) & (s.KickoffUTC <= pd.Timestamp(now) + pd.Timedelta(hours=hours))].sort_values(["KickoffUTC", "FixtureNumber"])
    seen = set()
    for r in due.itertuples():
        clubs = {r.HomeTeam, r.AwayTeam}
        if (r.FixtureNumber, reg["model_id"]) in have or clubs & held or clubs & seen:
            seen |= clubs; continue
        seen |= clubs
        ko = r.KickoffUTC.tz_convert(UK).tz_localize(None)
        x = pd.DataFrame([engine.build(r.HomeTeam, r.AwayTeam, ko)])[model.features]
        p = model.predict(x).iloc[0]
        out.append(book.append({
            "label": "LIVE", "fixture": int(r.FixtureNumber), "home": r.HomeTeam, "away": r.AwayTeam, "kickoff_utc": r.KickoffUTC.isoformat(),
            "generated_utc": now.isoformat(), "data_cutoff_utc": (now - timedelta(minutes=150)).isoformat(), "results_known": len(known),
            "model_id": reg["model_id"], "model_sha256": reg["sha256"], "code_commit": commit(),
            "expected_goals": {"home": float(p.HomeExpectedGoals), "away": float(p.AwayExpectedGoals)},
            "probabilities": {o: float(p[c]) for o, c in zip("HDA", PROBS)},
            "features": {k: None if pd.isna(v) else float(v) for k, v in x.iloc[0].items()}}, now))
    return out


def publish(now: datetime, folder: Path | None = None, path: Path = APP) -> int:
    """Rewrite the Streamlit file from live records that have not kicked off yet."""
    rows = [r for r in (Ledger("live", folder) if folder else Ledger("live")).read() if pd.Timestamp(r["kickoff_utc"]) > pd.Timestamp(now)]
    if not rows:
        return 0
    names = pd.read_csv(ORIGINAL_SCHEDULE).set_index("FixtureNumber")
    out = []
    for r in sorted(rows, key=lambda r: (r["kickoff_utc"], r["fixture"])):
        n, q = names.loc[r["fixture"]], r["probabilities"]; top = max("HDA", key=q.get)
        out.append({"FixtureNumber": r["fixture"], "Season": "2026-27", "Kickoff": pd.Timestamp(r["kickoff_utc"]).tz_convert(UK).tz_localize(None), "OfficialHomeTeam": n.OfficialHomeTeam, "OfficialAwayTeam": n.OfficialAwayTeam,
                    "HomeTeam": r["home"], "AwayTeam": r["away"], "ResultsAvailableBeforeFixture": r["results_known"], "HomeExpectedGoals": r["expected_goals"]["home"], "AwayExpectedGoals": r["expected_goals"]["away"],
                    **{c: q[o] for o, c in zip("HDA", PROBS)}, "MostLikelyOutcome": top, "MostLikelyOutcomeProbability": q[top],
                    "ModelFavourite": {"H": n.OfficialHomeTeam, "A": n.OfficialAwayTeam, "D": "Draw"}[top], "ForecastGeneratedUTC": r["generated_utc"], "ForecastLabel": "LIVE"})
    pd.DataFrame(out).to_csv(path, index=False, lineterminator="\n")
    return len(out)


def record_odds(raw: bytes, now: datetime, folder: Path | None = None) -> int:
    t = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig"); t = t[t.Div == "E0"]
    book = Ledger("odds", folder) if folder else Ledger("odds")
    if any(r["source_sha256"] == hashlib.sha256(raw).hexdigest() for r in book.read()):
        return 0  # the source has not changed since it was last recorded
    for r in t.to_dict("records"):
        prices = {k: r[k] for k in ("AvgH", "AvgD", "AvgA", "B365H", "B365D", "B365A", "MaxH", "MaxD", "MaxA") if pd.notna(r.get(k))}
        ko = pd.to_datetime(f"{r['Date']} {r['Time']}", dayfirst=True).tz_localize(UK).tz_convert("UTC")
        if prices and ko > pd.Timestamp(now):
            book.append({"home": r["HomeTeam"], "away": r["AwayTeam"], "kickoff_utc": ko.isoformat(), "retrieved_utc": now.isoformat(), "source": FD_FIXTURES, "source_sha256": hashlib.sha256(raw).hexdigest(), "prices": prices}, now)
    return len(t)


def read_closing(raw: bytes) -> pd.DataFrame:
    t = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig"); t = t[t.HomeTeam.notna()]
    names = pd.read_csv(ORIGINAL_SCHEDULE)[["FixtureNumber", "HomeTeam", "AwayTeam"]]
    t = t.merge(names, on=["HomeTeam", "AwayTeam"], how="left", validate="one_to_one")
    if t.FixtureNumber.isna().any():
        raise LedgerError("Unknown team names in the results file")
    return t[t[AVG].notna().all(axis=1)][["FixtureNumber", "HomeTeam", "AwayTeam", *AVG]]


def stored_closing() -> pd.DataFrame:
    old = pd.read_csv(EARLIER_CLOSING)[["FixtureNumber", "HomeTeam", "AwayTeam", *AVG]]
    return pd.concat([old, pd.read_csv(CLOSING)], ignore_index=True) if CLOSING.exists() else old


def record_closing(raw: bytes) -> int:
    """Append closing odds for fixtures not stored yet. Stored prices are never changed."""
    t, have = read_closing(raw), stored_closing()
    new = t[~t.FixtureNumber.isin(have.FixtureNumber)].sort_values("FixtureNumber")
    if len(new):
        (pd.concat([pd.read_csv(CLOSING), new]) if CLOSING.exists() else new).to_csv(CLOSING, index=False, lineterminator="\n")
    return len(new)


def scored_live(folder: Path | None = None) -> pd.DataFrame:
    res = load_results().set_index("FixtureNumber"); hist = pd.read_csv(ROOT / "data/raw/premier_league_goal_targets_2015_16_to_2025_26.csv").FTR
    odds = stored_closing().set_index("FixtureNumber"); rows = []
    for r in (Ledger("live", folder) if folder else Ledger("live")).read():
        n = r["fixture"]
        if n in res.index:
            o = res.FTR[n]; market = np.nan
            if n in odds.index:
                q = 1 / odds.loc[n, AVG].astype(float); market = -np.log(q[f"AvgC{o}"] / q.sum())
            rows.append({"Fixture": n, "Matchweek": (n - 1) // 10 + 1, "Home": r["home"], "Away": r["away"], "Score": f"{res.FTHG[n]}-{res.FTAG[n]}", "Kickoff": r["kickoff_utc"],
                         "GivenToResult": r["probabilities"][o], "Model": -np.log(r["probabilities"][o]), "Baseline": -np.log((hist == o).mean()), "Market": market})
    return pd.DataFrame(rows)


def evaluate(folder: Path | None = None) -> dict:
    d = scored_live(folder); m = d[d.Market.notna()]; gap = m.Model - m.Market
    out = {"live_forecasts_scored": len(d), "log_loss_model": d.Model.mean(), "log_loss_baseline": d.Baseline.mean(), "with_closing_odds": len(m),
           "log_loss_model_same_matches": m.Model.mean(), "log_loss_market_same_matches": m.Market.mean(), "gap_to_market": gap.mean()}
    i = np.random.default_rng(42).integers(0, len(gap), (10_000, len(gap)))
    out["gap_95_low"], out["gap_95_high"] = np.percentile(gap.to_numpy()[i].mean(axis=1), [2.5, 97.5])
    if folder is None:
        (HERE / "live_scorecard.json").write_text(json.dumps(out, indent=2, default=float) + "\n")
    return out


def weekly(now: datetime, folder: Path | None = None, out_dir: Path = UPDATES) -> Path:
    """One short update per week, live forecasts only. An existing update is never rewritten."""
    path = out_dir / f"{now:%Y-%m-%d}.md"
    if path.exists():
        return path
    e, d = evaluate(folder), scored_live(folder)
    recent = d[pd.to_datetime(d.Kickoff, utc=True) > pd.Timestamp(now) - pd.Timedelta(days=7)]
    coming = sorted((r for r in (Ledger("live", folder) if folder else Ledger("live")).read() if pd.Timestamp(r["kickoff_utc"]) > pd.Timestamp(now)), key=lambda r: r["kickoff_utc"])
    s = pd.read_csv(SCHEDULE) if SCHEDULE.exists() else None
    live = {r["fixture"] for r in (Ledger("live", folder) if folder else Ledger("live")).read()}
    missed = [] if s is None else sorted(set(s.FixtureNumber[(pd.to_datetime(s.KickoffUTC, utc=True) <= pd.Timestamp(now)) & (s.FixtureNumber >= 171)]) - live)
    t = [f"# Weekly update, {now.day} {now:%B %Y}", "", "Forecasts recorded before kick-off only. Backtested replays are not included.", "",
         "| Live record | |", "|---|---:|", f"| Forecasts scored | {e['live_forecasts_scored']} |", f"| Model log loss | {e['log_loss_model']:.4f} |", f"| Historical rates | {e['log_loss_baseline']:.4f} |",
         f"| Matches with closing odds | {e['with_closing_odds']} |", f"| Model on those matches | {e['log_loss_model_same_matches']:.4f} |", f"| Closing market | {e['log_loss_market_same_matches']:.4f} |",
         f"| Model minus market | {e['gap_to_market']:+.4f} (95% interval {e['gap_95_low']:+.3f} to {e['gap_95_high']:+.3f}) |", "",
         "Lower log loss is better. These are interim figures from a small sample. The formal comparison is made once, at the end of the season.", ""]
    if len(recent):
        t += ["## Results this week", "", "| Match | Score | Probability given to the result |", "|---|---:|---:|"] + [f"| {r.Home} v {r.Away} | {r.Score} | {r.GivenToResult:.0%} |" for r in recent.itertuples()] + [""]
    if coming:
        t += ["## Forecasts already recorded", "", "| Match | Home | Draw | Away |", "|---|---:|---:|---:|"] + [f"| {r['home']} v {r['away']} | {r['probabilities']['H']:.0%} | {r['probabilities']['D']:.0%} | {r['probabilities']['A']:.0%} |" for r in coming] + [""]
    t += [f"Fixtures missed since live recording resumed: {', '.join(map(str, missed)) if missed else 'none'}.", ""]
    out_dir.mkdir(parents=True, exist_ok=True); path.write_text("\n".join(t), encoding="utf-8")
    return path


def check(now: datetime) -> bool:
    """Operational check against the real feeds. Writes nothing to the project."""
    import tempfile
    ok, log = True, lambda name, good, note: print(f"{'PASS' if good else 'FAIL'}  {name}: {note}")
    s = read_fpl(json.loads(fetch(FPL + "fixtures/")), json.loads(fetch(FPL + "bootstrap-static/"))["teams"])
    led = load_results().merge(s[["FixtureNumber", "Finished", "FTHG", "FTAG", "KickoffUTC"]], on="FixtureNumber", suffixes=("", "_feed"))
    good = len(s) == 380; ok &= good; log("Fixture feed", good, f"{len(s)} fixtures, {int(s.Finished.sum())} finished")
    good = bool(led.Finished.all() and (led.FTHG == led.FTHG_feed).all() and (led.FTAG == led.FTAG_feed).all()); ok &= good
    log("Recorded results", good, f"{int(((led.FTHG == led.FTHG_feed) & (led.FTAG == led.FTAG_feed)).sum())} of {len(led)} match the feed")
    raw = fetch(FD_RESULTS); c = read_closing(raw).merge(pd.read_csv(EARLIER_CLOSING), on="FixtureNumber", suffixes=("", "_old"))
    same = np.all([np.isclose(c[k], c[k + "_old"]) for k in AVG], axis=0); good = len(c) == len(pd.read_csv(EARLIER_CLOSING)) and bool(same.all()); ok &= good
    log("Recorded closing odds", good, f"{int(same.sum())} of {len(c)} match a direct download; {len(read_closing(raw))} now available")
    if not same.all():
        print(c.loc[~same, ["FixtureNumber", "HomeTeam", "AwayTeam", *AVG, *[k + "_old" for k in AVG]]].to_string(index=False))
    f = pd.read_csv(io.BytesIO(fetch(FD_FIXTURES)), encoding="utf-8-sig"); good = {"Div", "Date", "Time", "HomeTeam", "AwayTeam", "AvgH", "AvgD", "AvgA"} <= set(f.columns); ok &= good
    log("Upcoming odds feed", good, f"{int((f.Div == 'E0').sum())} Premier League fixtures priced")
    global SCHEDULE
    keep = SCHEDULE
    with tempfile.TemporaryDirectory() as tmp:
        SCHEDULE = Path(tmp) / "schedule.csv"; s.to_csv(SCHEDULE, index=False)
        made = predict(now, 96, Path(tmp)); saved = {r["fixture"]: r for r in Ledger("live").read()}
        both = [r for r in made if r["fixture"] in saved and saved[r["fixture"]]["results_known"] == r["results_known"]]
        good = bool(made) and all(abs(r["probabilities"][o] - saved[r["fixture"]]["probabilities"][o]) < 1e-6 for r in both for o in "HDA"); ok &= good
        log("Trial forecast", good, f"{len(made)} fixtures forecast, {len(both)} compared with the recorded ones")
        for r in made:
            k = saved.get(r["fixture"]); print(f"      {r['home']} v {r['away']}, {r['kickoff_utc']}" + ("" if k is None or k["kickoff_utc"] == r["kickoff_utc"] else f"  KICKOFF MOVED from {k['kickoff_utc']}"))
    SCHEDULE = keep
    print("Operational check:", "PASS" if ok else "FAIL")
    return ok


def status(now: datetime, since: int = 171) -> dict:
    s = pd.read_csv(SCHEDULE) if SCHEDULE.exists() else None
    live = {r["fixture"] for r in Ledger("live").read()}
    out = {"chain_heads": {k: Ledger(k).verify() for k in KINDS}, "live_forecasts": len(live)}
    if s is not None:
        ko = pd.to_datetime(s.KickoffUTC, utc=True)
        out["missed"] = sorted(set(s.FixtureNumber[(ko <= pd.Timestamp(now)) & (s.FixtureNumber >= since)]) - live)
    return out


def commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def import_existing() -> None:
    """Copy forecasts saved before this system existed. Original files stay as the primary evidence."""
    reg, fc = registry(), ROOT / "outputs/forecasts/2026_27"
    if Ledger("live").read() or Ledger("replay").read():
        raise LedgerError("Import has already been done")
    files = [("live", f) for f in sorted(fc.glob("live_forecast_snapshot_*.csv"))] + [("replay", f) for f in sorted(fc.glob("replay_forecasts_*.csv"))]
    for kind, f in files:
        added = subprocess.run(["git", "log", "--diff-filter=A", "--format=%H %cI", "--", str(f)], cwd=ROOT, capture_output=True, text=True).stdout.split()
        for r in pd.read_csv(f).itertuples():
            ko = pd.Timestamp(r.Kickoff).tz_localize(UK).tz_convert("UTC")
            Ledger(kind).append({"label": kind.upper(), "fixture": int(r.FixtureNumber), "home": r.HomeTeam, "away": r.AwayTeam, "kickoff_utc": ko.isoformat(), "generated_utc": r.ForecastGeneratedUTC,
                                 "data_cutoff_utc": r.ForecastGeneratedUTC if kind == "live" else pd.Timestamp(r.KnowledgeCutoff).tz_localize(UK).tz_convert("UTC").isoformat(), "results_known": int(r.ResultsAvailableBeforeFixture),
                                 "model_id": reg["model_id"], "model_sha256": reg["sha256"], "expected_goals": {"home": r.HomeExpectedGoals, "away": r.AwayExpectedGoals},
                                 "probabilities": {"H": r.Probability_H, "D": r.Probability_D, "A": r.Probability_A},
                                 "imported_from": {"file": f.name, "file_sha256": hashlib.sha256(f.read_bytes()).hexdigest(), "first_commit": added[0] if added else None, "commit_time": added[1] if added else None}})


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=["update", "predict", "odds", "closing", "evaluate", "weekly", "check", "status", "verify", "import-existing"]); a.add_argument("--against")
    x, now = a.parse_args(), datetime.now(timezone.utc)
    if x.command == "update":
        s = read_fpl(json.loads(fetch(FPL + "fixtures/")), json.loads(fetch(FPL + "bootstrap-static/"))["teams"]); print("Results added:", update(s, now))
    elif x.command == "predict":
        for r in predict(now):
            print(r["fixture"], r["home"], "v", r["away"], {k: round(v, 3) for k, v in r["probabilities"].items()})
        print("Fixtures shown in the app:", publish(now))
    elif x.command == "odds":
        print("Priced fixtures:", record_odds(fetch(FD_FIXTURES), now))
    elif x.command == "closing":
        print("Closing odds added:", record_closing(fetch(FD_RESULTS)))
    elif x.command == "weekly":
        print("Weekly update:", weekly(now))
    elif x.command == "check":
        sys.exit(0 if check(now) else 1)
    elif x.command == "evaluate":
        print(json.dumps(evaluate(), indent=2, default=float))
    elif x.command == "status":
        print(json.dumps(status(now), indent=2, default=int))
    elif x.command == "import-existing":
        import_existing()
    else:
        registry()
        for k in KINDS:
            print(k, Ledger(k).verify())
            if x.against:
                old = subprocess.run(["git", "show", f"{x.against}:prospective/records/{k}.jsonl"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
                new = Ledger(k).path.read_text(encoding="utf-8") if Ledger(k).path.exists() else ""
                if old.returncode == 0 and not append_only(old.stdout, new):
                    raise LedgerError(f"{k}: past records differ from {x.against}")


if __name__ == "__main__":
    main()
