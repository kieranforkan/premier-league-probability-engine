"""Records for the frozen 2026-27 reference model.

    python prospective/run.py forecast    refresh fixtures and results, then forecast matches about 24 hours from kickoff
    python prospective/run.py report      full weekly evaluation (add --unless-done-today to skip a repeat)
    python prospective/run.py check       test the live feeds without writing anything
    python prospective/run.py status      gaps, failures and chain heads
    python prospective/run.py verify [--against GIT_REV]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "src")]
from ledger import KINDS, Ledger, LedgerError, append_only, of_record  # noqa: E402
from season_engine import (CLOSING_ODDS, EVALUATION, FORECASTS, MARKET_ODDS, ORIGINAL_SCHEDULE, PRODUCTION, PROBS,  # noqa: E402
                           FrozenModel, confidence, current_schedule, load_results, make_engine, outcome, sha256_file)
from season_engine import CURRENT_SCHEDULE as SCHEDULE, LEDGER as RESULTS  # noqa: E402

FPL = "https://fantasy.premierleague.com/api/"
FD_FIXTURES = "https://www.football-data.co.uk/fixtures.csv"
FD_RESULTS = "https://www.football-data.co.uk/mmz4281/2627/E0.csv"
CORRECTIONS, MOVES, CHECKS = HERE / "result_corrections.csv", HERE / "kickoff_changes.csv", EVALUATION / "data_checks.json"
PROTECTED = HERE / "protected_files.json"
EARLY, CLOSE = ["AvgH", "AvgD", "AvgA"], ["AvgCH", "AvgCD", "AvgCA"]
NAMES = {"Coventry City": "Coventry", "Hull City": "Hull", "Ipswich Town": "Ipswich", "Man Utd": "Man United", "Spurs": "Tottenham"}
APP = FORECASTS / "current_live_forecasts.csv"
UK, SETTLED = "Europe/London", pd.Timedelta(minutes=150)
WINDOW = 24.5       # hours before kickoff at which a match is forecast
WAIT_UNTIL = 3.0    # hours before kickoff at which a missing earlier result no longer delays the forecast
STALE_LIMIT = 6.0   # hours before kickoff within which the last saved schedule may be used if the feed is down
FIRST_RECORDED = 171


def registry() -> dict:
    r = json.loads((HERE / "registry.json").read_text())["reference"]
    actual = hashlib.sha256((ROOT / r["artefact"]).read_bytes()).hexdigest()
    if actual != r["sha256"]:
        raise LedgerError("The reference model file has changed. Register a new model instead")
    return r


def fetch(url: str, attempts: int = 4) -> bytes:
    for i in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pl-probability-engine"}), timeout=60) as x:
                return x.read()
        except Exception as error:
            if i == attempts - 1:
                raise RuntimeError(f"Could not read {url}: {error}") from error
            time.sleep(10 * 2 ** i)


def commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def uk(t) -> pd.Timestamp:
    return pd.Timestamp(t).tz_convert(UK).tz_localize(None)


# ---------------------------------------------------------------- fixtures and results
def read_fpl(fixtures: list, teams: list) -> pd.DataFrame:
    names = {t["id"]: NAMES.get(t["name"], t["name"]) for t in teams}
    base = pd.read_csv(ORIGINAL_SCHEDULE)[["FixtureNumber", "HomeTeam", "AwayTeam", "OfficialHomeTeam", "OfficialAwayTeam"]]
    f = pd.DataFrame([{"HomeTeam": names[x["team_h"]], "AwayTeam": names[x["team_a"]], "KickoffUTC": x["kickoff_time"],
                       "Finished": bool(x["finished"] or x.get("finished_provisional")) and x["team_h_score"] is not None and x["team_a_score"] is not None,
                       "FTHG": x["team_h_score"], "FTAG": x["team_a_score"]} for x in fixtures])
    s = base.merge(f, on=["HomeTeam", "AwayTeam"], how="left", validate="one_to_one")
    if len(f) != 380 or s.Finished.isna().any():
        raise LedgerError("Some fixtures are missing from the feed. Check team names")
    s["KickoffUTC"] = pd.to_datetime(s.KickoffUTC, utc=True)
    s["Finished"] = s.Finished.astype(bool)
    return s


def read_feed() -> pd.DataFrame:
    return read_fpl(json.loads(fetch(FPL + "fixtures/")), json.loads(fetch(FPL + "bootstrap-static/"))["teams"])


def log_rows(path: Path, header: list, rows: list) -> None:
    """Append rows to a log, skipping any already there. The first column is the time noticed."""
    old = list(csv.reader(path.open(encoding="utf-8")))[1:] if path.exists() else []
    seen = {tuple(r[1:]) for r in old}
    new = [r for r in rows if tuple(map(str, r[1:])) not in seen]
    if new:
        with path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerows(([] if path.stat().st_size else [header]) + new)


def update(schedule: pd.DataFrame, now: datetime, results_path: Path = RESULTS) -> dict:
    """Save the schedule and append settled results. A recorded score is never overwritten: a disagreement is logged."""
    stamp = now.isoformat(timespec="seconds")
    played = set(pd.read_csv(results_path).FixtureNumber)
    if SCHEDULE.exists():
        old = pd.to_datetime(pd.read_csv(SCHEDULE).set_index("FixtureNumber").KickoffUTC, utc=True, format="ISO8601")
        moved = [[stamp, r.FixtureNumber, r.HomeTeam, r.AwayTeam, old[r.FixtureNumber], r.KickoffUTC] for r in schedule.itertuples()
                 if r.FixtureNumber not in played and not (pd.isna(old[r.FixtureNumber]) and pd.isna(r.KickoffUTC)) and old[r.FixtureNumber] != r.KickoffUTC]
        log_rows(MOVES, ["NoticedUTC", "FixtureNumber", "HomeTeam", "AwayTeam", "PreviousKickoffUTC", "NewKickoffUTC"], moved)
    schedule.to_csv(SCHEDULE, index=False, lineterminator="\n")
    old = pd.read_csv(results_path).set_index("FixtureNumber")
    done = schedule[schedule.Finished & (schedule.KickoffUTC <= pd.Timestamp(now) - SETTLED)].sort_values(["KickoffUTC", "FixtureNumber"])
    added, clash = [], []
    for r in done.itertuples():
        if r.FixtureNumber in old.index:
            o = old.loc[r.FixtureNumber]
            if (int(o.FTHG), int(o.FTAG)) != (int(r.FTHG), int(r.FTAG)):
                clash.append([stamp, r.FixtureNumber, f"{o.FTHG}-{o.FTAG}", f"{int(r.FTHG)}-{int(r.FTAG)}"])
        else:
            added.append(f"{r.FixtureNumber},{uk(r.KickoffUTC)},{r.HomeTeam},{r.AwayTeam},{int(r.FTHG)},{int(r.FTAG)},{outcome([r.FTHG], [r.FTAG])[0]}")
    log_rows(CORRECTIONS, ["NoticedUTC", "FixtureNumber", "Recorded", "Source"], clash)
    if added:
        results_path.write_text(results_path.read_text().rstrip("\n") + "\n" + "\n".join(added) + "\n")
    return {"results_added": len(added), "score_disagreements": [c[1] for c in clash]}


# ---------------------------------------------------------------- forecasts
def due(now: datetime, hours: float, results: pd.DataFrame, records: list, model_id: str) -> tuple:
    """(matches to forecast now, matches waiting for an earlier result of one of their clubs)."""
    s = current_schedule()
    s = s[s.KickoffUTC.notna() & ~s.FixtureNumber.isin(results.FixtureNumber)].sort_values(["KickoffUTC", "FixtureNumber"])
    lead = (s.KickoffUTC - pd.Timestamp(now)) / pd.Timedelta(hours=1)
    ready, waiting = [], []
    for r, h in zip(s.itertuples(), lead):
        if not 1 / 12 < h <= hours or of_record(records, r.FixtureNumber, r.KickoffUTC.to_pydatetime(), model_id):
            continue
        clubs = {r.HomeTeam, r.AwayTeam}
        earlier = s[(s.KickoffUTC < r.KickoffUTC) & (s.HomeTeam.isin(clubs) | s.AwayTeam.isin(clubs))]
        (waiting if len(earlier) and h > WAIT_UNTIL else ready).append(r.FixtureNumber)
    return s[s.FixtureNumber.isin(ready)], waiting


def make_record(label: str, r, features: dict, p, known: int, now: datetime, cutoff: datetime, reg: dict) -> dict:
    return {"label": label, "fixture": int(r.FixtureNumber), "home": r.HomeTeam, "away": r.AwayTeam, "kickoff_utc": pd.Timestamp(r.KickoffUTC).isoformat(),
            "generated_utc": now.isoformat(), "data_cutoff_utc": cutoff.isoformat(), "results_known": known, "model_id": reg["model_id"],
            "model_sha256": reg["sha256"], "code_commit": commit(), "expected_goals": {"home": float(p.HomeExpectedGoals), "away": float(p.AwayExpectedGoals)},
            "probabilities": {o: float(p[c]) for o, c in zip("HDA", PROBS)}, "features": {k: None if pd.isna(v) else float(v) for k, v in features.items()}}


def predict(now: datetime, hours: float = WINDOW, folder: Path | None = None, results: pd.DataFrame | None = None, note: str | None = None) -> tuple:
    reg, model = registry(), FrozenModel()
    results = load_results() if results is None else results
    known = results[results.ActualKickoff <= uk(now) - SETTLED]
    engine, book = make_engine(known), Ledger("live", folder) if folder else Ledger("live")
    ready, waiting = due(now, hours, results, book.read(), reg["model_id"])
    out = []
    for r in ready.itertuples():
        x = pd.DataFrame([engine.build(r.HomeTeam, r.AwayTeam, r.Kickoff)])[model.features]
        body = make_record("LIVE", r, x.iloc[0].to_dict(), model.predict(x).iloc[0], len(known), now, now - timedelta(minutes=150), reg)
        out.append(book.append({**body, **({"note": note} if note else {})}, now))
    return out, waiting


def record_missed(now: datetime) -> list:
    """Played matches with no valid forecast are replayed and stored as REPLAY, never as LIVE."""
    reg, model, results = registry(), FrozenModel(), load_results()
    live, book = Ledger("live").read(), Ledger("replay")
    have, engine, out = {r["fixture"] for r in book.read()}, make_engine(results), []
    for r in results[results.FixtureNumber >= FIRST_RECORDED].itertuples():
        ko = r.ActualKickoff.tz_localize(UK).tz_convert("UTC")
        if r.FixtureNumber in have or of_record(live, r.FixtureNumber, ko.to_pydatetime(), reg["model_id"]):
            continue
        x = pd.DataFrame([engine.build(r.HomeTeam, r.AwayTeam, r.ActualKickoff)])[model.features]
        body = make_record("REPLAY", pd.Series({**r._asdict(), "KickoffUTC": ko}), x.iloc[0].to_dict(), model.predict(x).iloc[0],
                           len(engine.known(r.ActualKickoff)), now, (ko - SETTLED).to_pydatetime(), reg)
        out.append(book.append({**body, "reason": "No valid forecast was recorded before kickoff"}, now))
    return out


def publish(now: datetime, folder: Path | None = None, path: Path = APP) -> int:
    """The application's table: recorded forecasts for matches still to be played, otherwise the latest round."""
    s, reg = current_schedule().set_index("FixtureNumber"), registry()
    played, records = set(load_results().FixtureNumber), (Ledger("live", folder) if folder else Ledger("live")).read()
    rows = [r for n, k in s.KickoffUTC.dropna().items() if (r := of_record(records, n, k.to_pydatetime(), reg["model_id"]))]
    upcoming = [r for r in rows if r["fixture"] not in played and s.KickoffUTC[r["fixture"]] > pd.Timestamp(now)]
    if not upcoming and rows:
        last = max(s.Matchweek[r["fixture"]] for r in rows)
        upcoming = [r for r in rows if s.Matchweek[r["fixture"]] == last]
    out = []
    for r in sorted(upcoming, key=lambda r: (s.KickoffUTC[r["fixture"]], r["fixture"])):
        n, q = s.loc[r["fixture"]], r["probabilities"]
        top, row = max("HDA", key=q.get), {c: q[o] for o, c in zip("HDA", PROBS)}
        out.append({"FixtureNumber": r["fixture"], "Season": "2026-27", "Kickoff": n.Kickoff, "OfficialHomeTeam": n.OfficialHomeTeam, "OfficialAwayTeam": n.OfficialAwayTeam,
                    "HomeTeam": r["home"], "AwayTeam": r["away"], "ResultsAvailableBeforeFixture": r["results_known"], "HomeExpectedGoals": r["expected_goals"]["home"],
                    "AwayExpectedGoals": r["expected_goals"]["away"], **row, "MostLikelyOutcome": top, "MostLikelyOutcomeProbability": q[top],
                    "ModelFavourite": {"H": n.OfficialHomeTeam, "A": n.OfficialAwayTeam, "D": "Draw"}[top], "Confidence": confidence(row),
                    "ForecastGeneratedUTC": r["generated_utc"], "ForecastLabel": "LIVE"})
    if out:
        pd.DataFrame(out).to_csv(path, index=False, lineterminator="\n")
    return len(out)


# ---------------------------------------------------------------- odds
def record_odds(raw: bytes, now: datetime, folder: Path | None = None) -> int:
    """Prices for coming matches, with the time they were read."""
    t = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    t, digest = t[t.Div == "E0"], hashlib.sha256(raw).hexdigest()
    book, count = Ledger("odds", folder) if folder else Ledger("odds"), 0
    if any(r["source_sha256"] == digest for r in book.read()):
        return 0
    for r in t.to_dict("records"):
        prices = {k: r[k] for k in (*EARLY, "B365H", "B365D", "B365A", "MaxH", "MaxD", "MaxA") if pd.notna(r.get(k))}
        ko = pd.to_datetime(f"{r['Date']} {r['Time']}", dayfirst=True).tz_localize(UK).tz_convert("UTC")
        if prices and ko > pd.Timestamp(now):
            book.append({"home": r["HomeTeam"], "away": r["AwayTeam"], "kickoff_utc": ko.isoformat(), "retrieved_utc": now.isoformat(), "source": FD_FIXTURES, "source_sha256": digest, "prices": prices}, now)
            count += 1
    return count


def read_market(raw: bytes) -> pd.DataFrame:
    t = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    t = t[t.HomeTeam.notna()].merge(pd.read_csv(ORIGINAL_SCHEDULE)[["FixtureNumber", "HomeTeam", "AwayTeam"]], on=["HomeTeam", "AwayTeam"], how="left", validate="one_to_one")
    if t.FixtureNumber.isna().any():
        raise LedgerError("Unknown team names in the results file")
    t["FixtureNumber"] = t.FixtureNumber.astype(int)
    return t


def record_market(raw: bytes, path: Path = MARKET_ODDS) -> dict:
    """Append early and closing prices for matches not stored yet. Stored prices are never changed."""
    t = read_market(raw)
    full = t[t[CLOSE].notna().all(axis=1)][["FixtureNumber", "HomeTeam", "AwayTeam", *EARLY, *CLOSE]].sort_values("FixtureNumber")
    old = pd.read_csv(path) if path.exists() else full.iloc[0:0]
    new = full[~full.FixtureNumber.isin(old.FixtureNumber)]
    if len(new):
        pd.concat([x for x in (old, new) if len(x)]).to_csv(path, index=False, lineterminator="\n")
    both = old.merge(full, on="FixtureNumber", suffixes=("", "_new"))
    changed = both[~np.all([np.isclose(both[c], both[c + "_new"], equal_nan=True) for c in (*EARLY, *CLOSE)], axis=0)]
    scores = t.merge(load_results(), on="FixtureNumber", suffixes=("", "_ours"))
    wrong = scores[(scores.FTHG != scores.FTHG_ours) | (scores.FTAG != scores.FTAG_ours)]
    return {"matches_with_closing_odds": len(full), "odds_added": len(new), "prices_since_changed_at_source": changed.FixtureNumber.tolist(),
            "score_disagreements_with_odds_file": wrong.FixtureNumber.tolist()}


# ---------------------------------------------------------------- checks
def protected() -> list:
    return sorted(p for g in ("opening_round_*.csv", "live_forecast_snapshot_*.csv", "live_features_*.csv", "replay_forecasts_*.csv") for p in FORECASTS.glob(g)) \
        + sorted(p for p in PRODUCTION.glob("*") if p.is_file()) + [CLOSING_ODDS]


def verify(against: str | None = None) -> dict:
    """The model, the forecast records and every original forecast file must be unchanged."""
    registry()
    known = json.loads(PROTECTED.read_text())
    bad = [f for f, h in known.items() if not (ROOT / f).is_file() or sha256_file(ROOT / f) != h]
    if bad:
        raise LedgerError(f"Original files have changed: {bad}")
    heads = {}
    for k in KINDS:
        heads[k] = Ledger(k).verify()
        if against:
            old = subprocess.run(["git", "show", f"{against}:prospective/records/{k}.jsonl"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
            new = Ledger(k).path.read_text(encoding="utf-8") if Ledger(k).path.exists() else ""
            if old.returncode == 0 and not append_only(old.stdout, new):
                raise LedgerError(f"{k}: past records differ from {against}")
    return heads


def status(now: datetime) -> dict:
    s, live, reg = current_schedule(), Ledger("live").read(), registry()
    actual = load_results().set_index("FixtureNumber").ActualKickoff
    started = s[(s.FixtureNumber >= FIRST_RECORDED) & (s.KickoffUTC <= pd.Timestamp(now))]
    when = lambda r: actual[r.FixtureNumber].tz_localize(UK).tz_convert("UTC") if r.FixtureNumber in actual.index else r.KickoffUTC
    missed = [r.FixtureNumber for r in started.itertuples() if not of_record(live, r.FixtureNumber, when(r).to_pydatetime(), reg["model_id"])]
    counted = {id(x) for r in s[s.KickoffUTC.notna()].itertuples() if (x := of_record(live, r.FixtureNumber, when(r).to_pydatetime(), reg["model_id"]))}
    return {"fixtures_forecast": len({r["fixture"] for r in live}), "missed": missed, "no_date": s[s.KickoffUTC.isna()].FixtureNumber.tolist(),
            "superseded_forecasts": [{"fixture": r["fixture"], "for_kickoff": r["kickoff_utc"]} for r in live if id(r) not in counted]}


def check(now: datetime) -> bool:
    """Operational check against the real feeds. Writes nothing to the project."""
    import season_engine
    ok, log = True, lambda name, good, note: print(f"{'PASS' if good else 'FAIL'}  {name}: {note}")
    s = read_feed()
    led = load_results().merge(s[["FixtureNumber", "Finished", "FTHG", "FTAG", "KickoffUTC"]], on="FixtureNumber", suffixes=("", "_feed"))
    log("Fixture feed", True, f"{len(s)} fixtures, {int(s.Finished.sum())} finished")
    same = (led.FTHG == led.FTHG_feed) & (led.FTAG == led.FTAG_feed) & led.Finished
    good = bool(same.all()); ok &= good; log("Recorded results", good, f"{int(same.sum())} of {len(led)} match the feed")
    m = read_market(fetch(FD_RESULTS)); m = m[m[CLOSE].notna().all(axis=1)]
    old = pd.read_csv(CLOSING_ODDS).merge(m, on="FixtureNumber", suffixes=("", "_new"))
    same = np.all([np.isclose(old[c], old[c + "_new"]) for c in CLOSE], axis=0)
    good = len(old) == len(pd.read_csv(CLOSING_ODDS)) and bool(same.all()); ok &= good; log("Recorded closing odds", good, f"{int(same.sum())} of {len(old)} match the source file")
    good = bool(m[EARLY].notna().all(axis=1).mean() > 0.9); ok &= good; log("Early odds", good, f"{int(m[EARLY].notna().all(axis=1).sum())} of {len(m)} matches")
    f = pd.read_csv(io.BytesIO(fetch(FD_FIXTURES)), encoding="utf-8-sig"); good = {"Div", "Date", "Time", "HomeTeam", "AwayTeam", *EARLY} <= set(f.columns); ok &= good
    log("Coming prices", good, f"{int((f.Div == 'E0').sum())} Premier League matches priced")
    with tempfile.TemporaryDirectory() as tmp:
        keep, season_engine.CURRENT_SCHEDULE = season_engine.CURRENT_SCHEDULE, Path(tmp) / "schedule.csv"
        s.to_csv(season_engine.CURRENT_SCHEDULE, index=False)
        made, waiting = predict(now, 96, Path(tmp))
        season_engine.CURRENT_SCHEDULE = keep
        saved = {r["fixture"]: r for r in Ledger("live").read()}
        both = [r for r in made if r["fixture"] in saved and saved[r["fixture"]]["results_known"] == r["results_known"] and saved[r["fixture"]]["kickoff_utc"] == r["kickoff_utc"]]
        good = all(abs(r["probabilities"][o] - saved[r["fixture"]]["probabilities"][o]) < 1e-6 for r in both for o in "HDA"); ok &= good
        log("Trial forecast", good, f"{len(made)} matches in the next 96 hours, {len(both)} identical to the recorded forecasts, {len(waiting)} waiting for earlier results")
    print("Operational check:", "PASS" if ok else "FAIL")
    return ok


# ---------------------------------------------------------------- commands
def forecast(now: datetime) -> dict:
    out, hours, note = {"fixture_feed": "OK"}, WINDOW, None
    try:
        out.update(update(read_feed(), now))
    except Exception as error:
        out["fixture_feed"], hours, note = f"FAILED: {error}", STALE_LIMIT, "Fixture feed unavailable; last saved records used"
    made, waiting = predict(now, hours, note=note)
    if made:
        publish(now)
        try:
            out["prices_recorded"] = record_odds(fetch(FD_FIXTURES), now)
        except Exception as error:
            out["prices_recorded"] = f"FAILED: {error}"
    out.update(issued=[r["fixture"] for r in made], waiting=waiting, at_risk=[])
    if note:
        out["at_risk"] = due(now, 12, load_results(), Ledger("live").read(), registry()["model_id"])[0].FixtureNumber.tolist()
    return out


def report(now: datetime) -> dict:
    out = forecast(now)
    try:
        raw = fetch(FD_RESULTS)
        (ROOT / "data/raw/sources_2026_27/football_data_E0.csv").write_bytes(raw)
        out.update(record_market(raw), market_odds="OK")
    except Exception as error:
        out["market_odds"] = f"FAILED: {error}"
    out["recorded_as_missed"] = [r["fixture"] for r in record_missed(now)]
    publish(now)
    out["checked_utc"] = now.isoformat()
    CHECKS.write_text(json.dumps(out, indent=2, default=int) + "\n")
    import season_update
    season_update.main(now)
    return out


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=["forecast", "report", "check", "status", "verify"])
    a.add_argument("--against"); a.add_argument("--unless-done-today", action="store_true")
    x, now = a.parse_args(), datetime.now(timezone.utc).replace(microsecond=0)
    if x.command == "check":
        sys.exit(0 if check(now) else 1)
    if x.command == "status":
        print(json.dumps(status(now), indent=2, default=int)); return
    if x.command == "verify":
        print(json.dumps(verify(x.against), indent=2)); return
    info = EVALUATION / "run_info.json"
    if x.unless_done_today and info.exists() and json.loads(info.read_text()).get("ReportDate") == str(uk(now).date()):
        print("Today's report already exists"); return
    verify("HEAD")
    out = forecast(now) if x.command == "forecast" else report(now)
    print(json.dumps(out, indent=2, default=int)); verify("HEAD")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"changed={'true' if x.command == 'report' or out['issued'] else 'false'}\n")
    if out["at_risk"]:
        sys.exit(f"The fixture feed is down and these matches start within 12 hours without a forecast: {out['at_risk']}")


if __name__ == "__main__":
    main()
