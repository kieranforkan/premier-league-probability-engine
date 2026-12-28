"""End-to-end tests of the season workflow on a copy of the project, with a simulated clock and fixture feed."""
import importlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = ["season_engine", "season_data", "forecast_log", "issue_forecasts", "retrospective_forecasts", "evaluate_season"]
SPURS, HULL, EVERTON = 180, 176, 174    # Tottenham v Brighton, Hull v Leeds, Everton v Man City


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


@pytest.fixture
def season(tmp_path, monkeypatch):
    """The project as it stood after 170 matches, with an empty prospective log."""
    for d in ("src", "data/raw", "outputs/production_model", "outputs/forecasts", "outputs/evaluation"):
        shutil.copytree(ROOT / d, tmp_path / d, ignore=shutil.ignore_patterns("football_data", "__pycache__", "figures"))
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    for m in MODULES:
        sys.modules.pop(m, None)
    mod = {m: importlib.import_module(m) for m in MODULES}
    assert mod["season_engine"].ROOT == tmp_path

    class Season:
        engine, data, log, issue, retro, evaluate = (mod[m] for m in MODULES)
        overrides, down = {}, False

        def feed(self):
            ids = {v: k for k, v in self.data.FPL_CLUBS.items()}
            rows = []
            for r in self.base.itertuples():
                k = r.Kickoff.tz_localize("Europe/London").tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
                x = {"team_h": ids[r.HomeTeam], "team_a": ids[r.AwayTeam], "event": int(r.Matchweek), "kickoff_time": k,
                     "finished": False, "finished_provisional": False, "team_h_score": None, "team_a_score": None}
                if r.FixtureNumber in self.scores:
                    h, a = self.scores[r.FixtureNumber]
                    x.update(finished_provisional=True, team_h_score=h, team_a_score=a)
                x.update(self.overrides.get(r.FixtureNumber, {}))
                rows.append(x)
            return json.dumps(rows).encode()

        def download(self, url, attempts=4):
            if self.down:
                raise RuntimeError("source offline")
            return self.feed()

        def run(self, when, window=None):
            return self.issue.run(at(when), window or self.issue.WINDOW)

    s = Season()
    shutil.rmtree(s.engine.PROSPECTIVE, ignore_errors=True)
    lines = s.engine.LEDGER.read_text().splitlines()[:171]
    s.engine.LEDGER.write_text("\n".join(lines) + "\n")
    s.engine.CURRENT_SCHEDULE.write_text((ROOT / "tests" / "schedule_after_170.csv").read_text())
    for f in s.engine.FORECASTS.glob("retrospective_forecasts_*.csv"):
        if pd.read_csv(f).FixtureNumber.max() > 170:
            f.unlink()
    s.log.PROTECTED.unlink(missing_ok=True)
    s.data.KICKOFF_CHANGES.unlink(missing_ok=True)
    s.log.record_protected()
    s.base = s.engine.load_schedule()
    s.scores = {r.FixtureNumber: (r.FTHG, r.FTAG) for r in s.engine.load_results().itertuples()}
    monkeypatch.setattr(s.data, "download", s.download)
    return s


def test_issued_once_about_24_hours_ahead(season):
    assert season.run("2026-12-28T18:30")["Issued"] == []
    assert season.run("2026-12-28T19:10")["Issued"] == [HULL, SPURS]
    assert season.run("2026-12-28T19:50")["Issued"] == [EVERTON]
    assert season.run("2026-12-28T20:10")["Issued"] == []
    d = season.log.load()
    assert d.LeadHours.between(24, 24.5).all() and (d.ResultsUsed == 170).all()
    assert (pd.to_datetime(d.DataCutoffUTC) < pd.to_datetime(d.ForecastGeneratedUTC)).all()


def test_late_run_still_issues_but_never_after_kickoff(season):
    assert season.run("2026-12-29T19:00")["Issued"] == [HULL, EVERTON, SPURS] or \
        set(season.log.load().FixtureNumber) >= {HULL, EVERTON, SPURS}
    fresh = season.base[season.base.FixtureNumber == HULL]
    with pytest.raises(AssertionError, match="kicked off"):
        season.issue.issue(fresh, season.engine.load_results(), "Current", at("2026-12-29T19:31"))


def test_early_safeguard_is_followed_by_the_24_hour_forecast(season):
    assert HULL in season.run("2026-12-28T12:00", window=60)["Issued"]
    assert season.run("2026-12-28T13:00", window=60)["Issued"] == []
    assert HULL in season.run("2026-12-28T19:10")["Issued"]
    d = season.log.load()
    record = season.log.of_record(d, HULL, pd.Timestamp("2026-12-29 19:30"))
    assert record.Sequence == 2 and record.LeadHours < 24.5


def test_postponed_then_rescheduled(season):
    season.run("2026-12-28T19:10")
    season.overrides[HULL] = {"kickoff_time": None, "event": None}
    r = season.run("2026-12-29T10:00")
    assert r["KickoffChanges"] == 1 and HULL not in r["Issued"]
    season.overrides[HULL] = {"kickoff_time": "2027-02-17T19:45:00Z", "event": 27}
    assert HULL not in season.run("2026-12-30T10:00")["Issued"]
    r = season.run("2027-02-16T19:50")
    assert HULL in r["Issued"] or HULL in r["Waiting"]
    if HULL in r["Waiting"]:
        assert HULL in season.run("2027-02-17T17:30")["Issued"]
    d = season.log.load()
    assert d[d.FixtureNumber == HULL].Sequence.tolist() == [1, 2]
    assert season.log.of_record(d, HULL, pd.Timestamp("2027-02-17 19:45")).Sequence == 2
    assert season.log.of_record(d, HULL, pd.Timestamp("2026-12-29 19:30")).Sequence == 1


def test_short_delay_keeps_the_forecast(season):
    season.run("2026-12-28T19:10")
    season.overrides[HULL] = {"kickoff_time": "2026-12-29T20:30:00Z"}
    assert HULL not in season.run("2026-12-29T12:00")["Issued"]


def test_results_become_prospective_and_missed_matches_do_not(season):
    season.run("2026-12-28T19:10")                       # Hull and Spurs forecast, Everton not
    season.scores.update({HULL: (1, 0), SPURS: (2, 2), EVERTON: (0, 1)})
    season.data.refresh(market=False, now=at("2026-12-29T23:30"))
    assert len(season.engine.load_results()) == 173
    season.retro.main.__globals__["datetime"] = type("Clock", (), {"now": staticmethod(lambda tz=None: at("2026-12-30T09:00"))})
    assert season.retro.main() == 1
    info = season.evaluate.main(at("2027-01-04T09:00"))
    d = pd.read_csv(season.engine.EVALUATION / "scored_fixtures.csv").set_index("FixtureNumber")
    assert d.Evaluation[HULL] == d.Evaluation[SPURS] == "Prospective" and d.Cohort[HULL] == "24-hour"
    assert d.Evaluation[EVERTON] == "Retrospective" and d.Cohort[EVERTON] == "Missed"
    assert info["MissedFixtures"] == [EVERTON]
    s = pd.read_csv(season.engine.EVALUATION / "summary.csv").set_index("Set")
    assert s.Matches.to_dict() == {"Prospective": 22, "Retrospective": 151, "Combined": 173}
    logged = season.log.load().set_index("FixtureNumber")
    assert abs(d.Probability_H[HULL] - logged.Probability_H[HULL]) < 1e-15


def test_a_match_in_progress_is_not_a_result(season):
    season.scores[HULL] = (1, 0)
    season.data.refresh(market=False, now=at("2026-12-29T20:30"))
    assert HULL not in set(season.engine.load_results().FixtureNumber)


def test_club_with_unrecorded_result_waits(season):
    r = season.run("2027-01-01T20:30")                   # 29-30 December results never arrived
    assert r["Issued"] == [] and len(r["Waiting"]) > 0


def test_feed_outage(season):
    season.down = True
    r = season.run("2026-12-28T20:20")
    assert r["Issued"] == [] and r["AtRisk"] == []
    assert season.run("2026-12-29T09:00")["AtRisk"] != []
    r = season.run("2026-12-29T14:30")
    assert HULL in r["Issued"]
    assert season.log.load().InputStatus.str.contains("unavailable").all()


def test_score_disagreement_is_reported_not_applied(season):
    season.scores[170] = (5, 5)
    r = season.data.refresh(market=False, now=at("2026-12-29T09:00"))
    assert r["ScoreDisagreementsWithFeed"] == [170]
    x = season.engine.load_results().set_index("FixtureNumber").loc[170]
    assert (x.FTHG, x.FTAG) == (1, 0)


@pytest.mark.parametrize("edit", [lambda t: t.replace("Hull", "Hul1", 1), lambda t: "\n".join(t.splitlines()[:-1]) + "\n"])
def test_log_tampering_is_detected(season, edit):
    root = season.engine.ROOT
    season.run("2026-12-28T19:10")
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    for c in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *c], check=True)
    season.log.verify()
    p = season.engine.FORECAST_LOG
    p.write_text(edit(p.read_text()))
    with pytest.raises(AssertionError):
        season.log.verify()


def test_protected_files_cannot_change(season):
    p = season.engine.FORECASTS / "live_forecast_snapshot_20260828T133549Z.csv"
    p.write_text(p.read_text().replace("0.19", "0.29", 1))
    with pytest.raises(AssertionError, match="Protected"):
        season.log.verify()


def test_market_file_replaces_page_readings(season):
    e = pd.read_csv(ROOT / "data/raw/sources_2026_27/football_data_E0_web_extract.csv")
    for c in "HDA":
        e[f"Avg{c}"] = e[f"AvgC{c}"] * 1.01
    e.loc[0, "AvgCH"] = 1.25
    r = season.data.apply_e0(season.data.parse_e0(e.to_csv(index=False).encode()))
    assert r["ClosingOddsRevised"] == [1] and r["ScoreDisagreements"] == [] and r["ResultsAddedFromE0"] == 0
    o = pd.read_csv(season.engine.MARKET_ODDS)
    assert len(o) == 160 and o.EarlyH.notna().all()
