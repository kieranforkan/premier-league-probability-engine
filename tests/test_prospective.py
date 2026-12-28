"""Tests of the forecast record and weekly evaluation, on a copy of the project with a simulated clock and feeds."""
import importlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = ["season_engine", "ledger", "run", "leakage_tests", "season_evaluation", "season_charts", "season_report", "season_update"]
HULL, SPURS, EVERTON = 176, 180, 174       # 29 December: 19:30, 19:30, 20:15
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
KO = NOW + timedelta(hours=30)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


@pytest.fixture
def p(tmp_path, monkeypatch):
    """The project after 170 matches, with only the 20 original forecasts on the live record."""
    skip = shutil.ignore_patterns("football_data", "football_data_E0.csv", "__pycache__", "figures")
    for d in ("src", "prospective", "data/raw", "outputs/production_model", "outputs/forecasts", "outputs/evaluation", "assets", "docs"):
        shutil.copytree(ROOT / d, tmp_path / d, ignore=skip)
    shutil.copy(ROOT / "README.md", tmp_path)
    for path in reversed([str(tmp_path / "prospective"), str(tmp_path / "src")]):
        monkeypatch.syspath_prepend(path)
    for m in MODULES:
        sys.modules.pop(m, None)
    mod = {m: importlib.import_module(m) for m in MODULES if m != "season_update"}
    run, engine, ledger = mod["run"], mod["season_engine"], mod["ledger"]
    assert run.ROOT == engine.ROOT == tmp_path
    for path, keep in ((ledger.RECORDS / "live.jsonl", 20), (ledger.RECORDS / "replay.jsonl", 150), (engine.LEDGER, 171)):
        path.write_text("\n".join(path.read_text().splitlines()[:keep]) + "\n")
    for path in (ledger.RECORDS / "odds.jsonl", engine.MARKET_ODDS, run.CORRECTIONS, run.MOVES, engine.EVALUATION / "weekly_history.csv"):
        path.unlink(missing_ok=True)

    class Project:
        base = pd.read_csv(engine.REFRESHED_SCHEDULE, parse_dates=["Kickoff"])
        scores = {r.FixtureNumber: (int(r.FTHG), int(r.FTAG)) for r in engine.load_results().itertuples()}
        moves, down = {}, False

        def feed(self):
            back = {v: k for k, v in run.NAMES.items()}
            clubs = sorted(set(self.base.HomeTeam))
            rows = []
            for x in self.base.itertuples():
                k = x.Kickoff.tz_localize("Europe/London").tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
                s = self.scores.get(x.FixtureNumber)
                rows.append({"team_h": clubs.index(x.HomeTeam), "team_a": clubs.index(x.AwayTeam), "kickoff_time": self.moves.get(x.FixtureNumber, k),
                             "finished": False, "finished_provisional": s is not None, "team_h_score": s and s[0], "team_a_score": s and s[1]})
            return rows, [{"id": i, "name": back.get(c, c)} for i, c in enumerate(clubs)]

        def fetch(self, url, attempts=4):
            if self.down:
                raise RuntimeError("source offline")
            if "fixtures/" in url:
                return json.dumps(self.feed()[0]).encode()
            if "bootstrap" in url:
                return json.dumps({"teams": self.feed()[1]}).encode()
            if url == run.FD_FIXTURES:
                return b"Div,Date,Time,HomeTeam,AwayTeam,AvgH,AvgD,AvgA\nE0,29/12/2026,19:30,Hull,Leeds,3.4,3.4,2.1\nE1,29/12/2026,19:30,P,Q,2,3,4\n"
            return self.odds_file()

        def odds_file(self):
            e = pd.read_csv(engine.SOURCES / "football_data_E0_web_extract.csv")
            for c in "HDA":
                e[f"Avg{c}"] = (e[f"AvgC{c}"] * 1.02).round(2)
            return e.to_csv(index=False).encode()

        def go(self, when):
            return run.forecast(at(when))

        def live(self):
            return ledger.Ledger("live").read()

        def counted(self, fixture, kickoff):
            return ledger.of_record(self.live(), fixture, at(kickoff), "reference-2026-27-v1")

    out = Project()
    out.run, out.engine, out.ledger, out.mod = run, engine, ledger, mod
    monkeypatch.setattr(run, "fetch", out.fetch)
    return out


# ---------------------------------------------------------------- the record
def entry(fixture=1, **k):
    return {"fixture": fixture, "kickoff_utc": KO.isoformat(), "generated_utc": NOW.isoformat(), "model_id": "m", "model_sha256": "x", "data_cutoff_utc": NOW.isoformat(),
            "results_known": 170, "probabilities": {"H": 0.5, "D": 0.25, "A": 0.25}, **k}


def test_chain_detects_edits_deletions_and_reordering(p, tmp_path):
    book = p.ledger.Ledger("live", tmp_path / "x")
    for i in range(3):
        book.append(entry(i), NOW)
    book.verify()
    lines = book.path.read_text().splitlines()
    edited = json.loads(lines[1])
    edited["probabilities"]["H"] = 0.6
    for bad in ([lines[0], json.dumps(edited), lines[2]], [lines[0], lines[2]], [lines[1], lines[0], lines[2]]):
        book.path.write_text("\n".join(bad) + "\n")
        with pytest.raises(p.ledger.LedgerError):
            book.verify()


def test_live_refuses_late_duplicate_and_invalid_forecasts(p, tmp_path):
    book, error = p.ledger.Ledger("live", tmp_path / "x"), p.ledger.LedgerError
    book.append(entry(1), NOW)
    with pytest.raises(error, match="already"):
        book.append(entry(1), NOW)
    with pytest.raises(error, match="already"):
        book.append(entry(1, kickoff_utc=(KO + timedelta(hours=20)).isoformat()), NOW)
    with pytest.raises(error, match="replay"):
        book.append(entry(2, generated_utc=(KO + timedelta(minutes=1)).isoformat()), KO + timedelta(minutes=2))
    with pytest.raises(error, match="passed"):
        book.append(entry(2), KO + timedelta(minutes=1))       # backdated generation time
    with pytest.raises(error, match="sum to 1"):
        book.append(entry(2, probabilities={"H": 0.5, "D": 0.5, "A": 0.5}), NOW)
    book.append(entry(1, kickoff_utc=(KO + timedelta(days=40)).isoformat()), NOW)   # rearranged match
    assert len(book.read()) == 2


def test_original_files_and_committed_records_are_intact():
    sys.path[:0] = [str(ROOT / "prospective"), str(ROOT / "src")]
    for m in MODULES:
        sys.modules.pop(m, None)
    run = importlib.import_module("run")
    run.verify()
    live = run.Ledger("live").read()
    assert all(pd.Timestamp(r["generated_utc"]) < pd.Timestamp(r["kickoff_utc"]) for r in live)
    assert [r["fixture"] for r in live[:20]] == list(range(1, 21))


def test_changed_original_file_is_detected(p):
    f = p.engine.FORECASTS / "live_forecast_snapshot_20260828T133549Z.csv"
    f.write_text(f.read_text().replace("0.19", "0.29", 1))
    with pytest.raises(p.ledger.LedgerError, match="Original files"):
        p.run.verify()


# ---------------------------------------------------------------- timing
def test_forecast_once_about_24_hours_ahead(p):
    assert p.go("2026-12-28T18:17")["issued"] == []
    assert p.go("2026-12-28T19:17")["issued"] == [HULL, SPURS]
    assert p.go("2026-12-28T20:17")["issued"] == [EVERTON]
    assert p.go("2026-12-28T21:17")["issued"] == []
    new = p.live()[20:]
    assert all(23.5 < (at(r["kickoff_utc"][:19]) - at(r["generated_utc"][:19])).total_seconds() / 3600 <= 24.5 for r in new)
    saved = pd.read_csv(ROOT / "outputs/forecasts/2026_27/live_forecast_snapshot_20261228T115250Z.csv").set_index("FixtureNumber")
    assert all(abs(r["probabilities"]["H"] - saved.Probability_H[r["fixture"]]) < 1e-9 for r in new)
    app = pd.read_csv(p.run.APP)
    assert set(app.FixtureNumber) == {HULL, SPURS, EVERTON} and (app.ForecastLabel == "LIVE").all()


def test_never_after_kickoff(p):
    assert not {HULL, SPURS} & set(p.go("2026-12-29T19:31")["issued"])


def test_match_in_progress_is_not_a_result(p):
    p.scores[HULL] = (1, 0)
    p.go("2026-12-29T20:30")
    assert HULL not in set(p.engine.load_results().FixtureNumber)


# ---------------------------------------------------------------- postponed and missed matches
def test_postponed_then_rescheduled(p):
    p.go("2026-12-28T19:17")
    p.moves[HULL] = None
    assert HULL not in p.go("2026-12-29T10:17")["issued"]
    assert p.run.status(at("2026-12-29T10:17"))["no_date"] == [HULL]
    p.moves[HULL] = "2027-02-17T19:45:00Z"
    assert HULL not in p.go("2026-12-30T10:17")["issued"]
    for n in p.base.FixtureNumber[(p.base.Kickoff < "2027-02-16") & (p.base.FixtureNumber != HULL)]:
        p.scores.setdefault(int(n), (1, 1))
    assert HULL in p.go("2027-02-16T19:50")["issued"]
    both = [r for r in p.live() if r["fixture"] == HULL]
    assert len(both) == 2 and p.counted(HULL, "2027-02-17T19:45")["sequence"] == both[1]["sequence"]
    assert p.run.status(at("2027-02-16T20:00"))["superseded_forecasts"] == [{"fixture": HULL, "for_kickoff": both[0]["kickoff_utc"]}]
    moves = pd.read_csv(p.run.MOVES)
    assert (moves.FixtureNumber == HULL).sum() == 2


def test_short_delay_keeps_the_forecast(p):
    p.go("2026-12-28T19:17")
    p.moves[HULL] = "2026-12-29T20:30:00Z"
    assert HULL not in p.go("2026-12-29T12:17")["issued"]
    assert p.counted(HULL, "2026-12-29T20:30")


def test_missed_match_is_replayed_and_never_live(p):
    p.go("2026-12-28T19:17")
    p.scores.update({HULL: (1, 0), SPURS: (2, 2), EVERTON: (0, 1)})
    p.go("2026-12-29T23:30")
    assert [r["fixture"] for r in p.run.record_missed(at("2026-12-30T09:00"))] == [EVERTON]
    assert p.run.record_missed(at("2026-12-30T10:00")) == []
    e = p.mod["season_evaluation"]
    info = e.main(at("2026-12-30T09:00"))
    d = pd.read_csv(p.engine.EVALUATION / "scored_fixtures.csv").set_index("FixtureNumber")
    assert d.Evaluation[HULL] == d.Evaluation[SPURS] == "Prospective"
    assert d.Evaluation[EVERTON] == "Retrospective" and d.Cohort[EVERTON] == "Missed" and info["MissedFixtures"] == [EVERTON]
    assert pd.read_csv(p.engine.EVALUATION / "summary.csv").set_index("Set").Matches.to_dict() == {"Prospective": 22, "Retrospective": 151, "Combined": 173}


def test_club_with_missing_result_waits(p):
    r = p.go("2027-01-01T20:17")
    assert r["issued"] == [] and r["waiting"]


# ---------------------------------------------------------------- sources
def test_feed_outage(p):
    p.down = True
    assert p.go("2026-12-28T20:17")["issued"] == []
    assert p.go("2026-12-29T09:17")["at_risk"]
    r = p.go("2026-12-29T14:17")
    assert HULL in r["issued"] and r["fixture_feed"].startswith("FAILED")
    assert "unavailable" in p.live()[-1]["note"]


def test_score_disagreement_is_logged_once_and_not_applied(p):
    p.scores[170] = (5, 5)
    assert p.go("2026-12-28T13:17")["score_disagreements"] == p.go("2026-12-28T14:17")["score_disagreements"] == [170]
    assert len(pd.read_csv(p.run.CORRECTIONS)) == 1
    x = p.engine.load_results().set_index("FixtureNumber").loc[170]
    assert (x.FTHG, x.FTAG) == (1, 0)


def test_market_prices_are_stored_once_and_never_changed(p):
    assert p.run.record_market(p.odds_file())["odds_added"] == 160
    changed = pd.read_csv(p.engine.SOURCES / "football_data_E0_web_extract.csv").assign(AvgH=2.0, AvgD=3.0, AvgA=4.0)
    r = p.run.record_market(changed.to_csv(index=False).encode())
    assert r["odds_added"] == 0 and len(r["prices_since_changed_at_source"]) == 160
    o = p.mod["season_evaluation"].market_odds().set_index("FixtureNumber")
    assert len(o) == 160 and o.AvgCH[1] == 1.2 and o.AvgH[1] == 1.22


def test_weekly_report_covers_every_section(p):
    p.go("2026-12-28T19:17")
    p.run.record_market(p.odds_file())
    now = at("2027-01-04T09:00")
    p.mod["season_evaluation"].main(now); p.mod["season_charts"].main(); p.mod["season_report"].main()
    text = (p.engine.ROOT / "reports" / "2026_27_season_report.md").read_text(encoding="utf-8")
    for part in ("Prospective", "Retrospective", "Combined", "Opening market", "Closing market", "95% interval", "Calibration", "Share of historical-to-market gap closed", "Limitations"):
        assert part in text
    update = p.engine.ROOT / "docs" / "weekly_updates" / "2027-01-04.md"
    body = update.read_text(encoding="utf-8")
    assert "| Forecasts scored | 20 |" in body and "Hull v Leeds" in body and "replays are not included" in body
    update.write_text("kept")
    p.mod["season_report"].main()
    assert update.read_text() == "kept"
    assert len(list((p.engine.EVALUATION / "figures").glob("*.png"))) == 7
