import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "prospective"), str(ROOT / "src")]
import run  # noqa: E402
from ledger import Ledger, LedgerError, append_only  # noqa: E402

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
KO = NOW + timedelta(hours=30)


def entry(fixture=1, **k):
    return {"fixture": fixture, "kickoff_utc": KO.isoformat(), "generated_utc": NOW.isoformat(), "model_id": "m", "model_sha256": "x", "data_cutoff_utc": NOW.isoformat(),
            "results_known": 170, "probabilities": {"H": 0.5, "D": 0.25, "A": 0.25}, **k}


def test_chain_detects_edits_deletions_and_reordering(tmp_path):
    book = Ledger("live", tmp_path)
    for i in range(3):
        book.append(entry(i), NOW)
    book.verify(); lines = book.path.read_text().splitlines()
    edited = json.loads(lines[1]); edited["probabilities"]["H"] = 0.6
    for bad in ([lines[0], json.dumps(edited), lines[2]], [lines[0], lines[2]], [lines[1], lines[0], lines[2]]):
        book.path.write_text("\n".join(bad) + "\n")
        with pytest.raises(LedgerError):
            book.verify()


def test_live_refuses_late_duplicate_and_invalid_forecasts(tmp_path):
    book = Ledger("live", tmp_path); book.append(entry(1), NOW)
    with pytest.raises(LedgerError, match="already"):
        book.append(entry(1), NOW)
    with pytest.raises(LedgerError, match="replay"):
        book.append(entry(2, generated_utc=(KO + timedelta(minutes=1)).isoformat()), KO + timedelta(minutes=2))
    with pytest.raises(LedgerError, match="passed"):
        book.append(entry(2), KO + timedelta(minutes=1))  # backdated generation time
    with pytest.raises(LedgerError, match="sum to 1"):
        book.append(entry(2, probabilities={"H": 0.5, "D": 0.5, "A": 0.5}), NOW)
    assert len(book.read()) == 1


def test_append_only_comparison():
    assert append_only("a\nb\n", "a\nb\nc\n") and not append_only("a\nb\n", "a\nx\nc\n") and not append_only("a\nb\n", "a\n")


def feed():
    s = pd.read_csv(ROOT / "data/raw/premier_league_fixtures_2026_27_refreshed_20261228.csv", parse_dates=["Kickoff"])
    r = pd.read_csv(ROOT / "data/raw/premier_league_results_2026_27.csv").set_index("FixtureNumber")
    back = {v: k for k, v in run.NAMES.items()}; teams = [{"id": i, "name": back.get(t, t)} for i, t in enumerate(sorted(set(s.HomeTeam)), 1)]; ids = {run.NAMES.get(t["name"], t["name"]): t["id"] for t in teams}
    fx = [{"team_h": ids[x.HomeTeam], "team_a": ids[x.AwayTeam], "kickoff_time": x.Kickoff.tz_localize(run.UK).tz_convert("UTC").isoformat(), "finished": x.FixtureNumber <= 170,
           "team_h_score": int(r.FTHG[x.FixtureNumber]) if x.FixtureNumber <= 170 else None, "team_a_score": int(r.FTAG[x.FixtureNumber]) if x.FixtureNumber <= 170 else None} for x in s.itertuples()]
    return fx, teams


def test_pipeline_matches_the_saved_live_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "SCHEDULE", tmp_path / "schedule.csv"); monkeypatch.setattr(run, "CORRECTIONS", tmp_path / "c.csv")
    fx, teams = feed(); s = run.read_fpl(fx, teams); copy = tmp_path / "results.csv"
    full = (ROOT / "data/raw/premier_league_results_2026_27.csv").read_text().splitlines()[:171]
    copy.write_text("\n".join(full[:-10]) + "\n")
    assert run.update(s, NOW, copy) == 10 and run.update(s, NOW, copy) == 0
    known = run.load_results(copy)
    assert len(known) == 170
    first = run.predict(NOW, 72, tmp_path, known)
    assert run.predict(NOW, 72, tmp_path, known) == []  # first forecast stands
    saved = pd.read_csv(ROOT / "outputs/forecasts/2026_27/live_forecast_snapshot_20261228T115250Z.csv").set_index("FixtureNumber")
    assert {r["fixture"] for r in first} == set(saved.index)
    for r in first:
        assert abs(r["probabilities"]["H"] - saved.Probability_H[r["fixture"]]) < 1e-9
    app = tmp_path / "app.csv"
    assert run.publish(NOW, tmp_path, app) == 10
    a, b = pd.read_csv(app).set_index("FixtureNumber"), pd.read_csv(run.APP).set_index("FixtureNumber")
    assert (a.ModelFavourite == b.ModelFavourite.reindex(a.index)).all() and set(b.columns) - set(a.columns) <= {"ModalHomeGoals", "ModalAwayGoals", "ModalScoreProbability"}
    fx[0]["team_h_score"] += 1
    with pytest.raises(LedgerError, match="disagrees"):
        run.update(run.read_fpl(fx, teams), NOW, copy)


def test_missing_result_holds_back_that_clubs_forecast(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "SCHEDULE", tmp_path / "schedule.csv")
    fx, teams = feed(); s = run.read_fpl(fx, teams); s.to_csv(run.SCHEDULE, index=False)
    known = run.load_results(); known = known[(known.FixtureNumber != 166) & (known.FixtureNumber <= 170)]  # Hull v Liverpool missing
    made = {r["fixture"] for r in run.predict(NOW, 72, tmp_path, known)}
    assert 176 not in made and 171 not in made and 180 in made


def test_odds_are_timestamped_and_skip_started_matches(tmp_path):
    raw = b"Div,Date,Time,HomeTeam,AwayTeam,AvgH,AvgD,AvgA\nE0,29/12/2026,19:30,Hull,Leeds,3.4,3.4,2.1\nE0,28/12/2026,11:00,X,Y,2,3,4\nE1,29/12/2026,19:30,P,Q,2,3,4\n"
    run.record_odds(raw, NOW, tmp_path); r = Ledger("odds", tmp_path).read()
    assert len(r) == 1 and r[0]["home"] == "Hull" and r[0]["retrieved_utc"] == NOW.isoformat()


def test_closing_odds_are_appended_once_and_never_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "CLOSING", tmp_path / "closing.csv")
    raw = b"Div,HomeTeam,AwayTeam,AvgCH,AvgCD,AvgCA\nE0,Arsenal,Coventry,9,9,9\nE0,Hull,Liverpool,5,4,1.6\nE0,Hull,Leeds,,,\n"
    assert run.record_closing(raw) == 1 and run.record_closing(raw) == 0
    c = run.stored_closing().set_index("FixtureNumber")
    assert len(c) == 161 and c.AvgCH[1] == 1.2 and c.AvgCH[166] == 5


def test_weekly_update_uses_live_forecasts_only(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "SCHEDULE", tmp_path / "none.csv"); (tmp_path / "live.jsonl").write_bytes((run.HERE / "records/live.jsonl").read_bytes())
    text = run.weekly(NOW, tmp_path, tmp_path / "w").read_text(encoding="utf-8")
    first20 = pd.read_csv(ROOT / "outputs/evaluation/2026_27/summary.csv").set_index("Set").loc["LIVE"]
    assert "| Forecasts scored | 20 |" in text and f"{first20.LL_Model:.4f}" in text and f"{first20.LL_Market:.4f}" in text and "replays are not included" in text
    assert "Hull v Leeds" in text


def test_reference_model_and_committed_records():
    run.registry()
    for k in run.KINDS:
        Ledger(k).verify()
    assert all(run.pd.Timestamp(r["generated_utc"]) < run.pd.Timestamp(r["kickoff_utc"]) for r in Ledger("live").read())
