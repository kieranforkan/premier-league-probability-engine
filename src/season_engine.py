"""Frozen-model season engine for 2026-27.

A script port of notebook 11, section 11. The model, imputer, scaler, features
and Elo settings are loaded or copied unchanged. One rule differs from the
notebook: a result counts as known only if its kickoff was at least
KNOWN_AFTER (150 minutes) before the data cut-off. The notebook used
"ActualKickoff < kickoff". The cut-off is the target kickoff for retrospective
forecasts and the moment of issue for prospective ones.

Nothing in this module writes to disk.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.stats import poisson

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = ROOT / "outputs" / "production_model"
FORECASTS = ROOT / "outputs" / "forecasts" / "2026_27"
EVALUATION = ROOT / "outputs" / "evaluation" / "2026_27"
HISTORY = ROOT / "data" / "raw" / "premier_league_goal_targets_2015_16_to_2025_26.csv"
ORIGINAL_SCHEDULE = ROOT / "data" / "raw" / "premier_league_fixtures_2026_27_official.csv"
REFRESHED_SCHEDULE = ROOT / "data" / "raw" / "premier_league_fixtures_2026_27_refreshed_20261228.csv"
CURRENT_SCHEDULE = ROOT / "prospective" / "schedule_latest.csv"
LEDGER = ROOT / "data" / "raw" / "premier_league_results_2026_27.csv"
MARKET_ODDS = ROOT / "data" / "raw" / "premier_league_market_odds_2026_27.csv"
CLOSING_ODDS = ROOT / "data" / "raw" / "premier_league_closing_odds_2026_27.csv"
SOURCES = ROOT / "data" / "raw" / "sources_2026_27"

INITIAL_ELO, ELO_K, ELO_HOME_ADVANTAGE, ELO_SCALE = 1500.0, 20.0, 50.0, 400.0
KNOWN_AFTER = pd.Timedelta(minutes=150)
PROBS = ["Probability_H", "Probability_D", "Probability_A"]
XG = ["HomeExpectedGoals", "AwayExpectedGoals"]
FORM = ["Points", "GoalsFor", "GoalsAgainst", "GoalDifference", "WinRate"]


# ---------------------------------------------------------------- model
def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_hashes() -> pd.DataFrame:
    """Joblib is checked as is. Text artefacts were hashed with Windows line endings."""
    recorded = json.loads((PRODUCTION / "production_artifact_hashes.json").read_text())
    rows = []
    for rel, want in recorded.items():
        raw = (ROOT / rel).read_bytes()
        crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        binary = rel.endswith(".joblib")
        rows.append({
            "Artifact": Path(rel).name,
            "Method": "as is" if binary else "LF converted to CRLF",
            "MatchAsIs": _sha256(raw) == want,
            "Match": _sha256(raw if binary else crlf) == want,
        })
    return pd.DataFrame(rows)


class FrozenModel:
    def __init__(self):
        b = joblib.load(PRODUCTION / "production_model_bundle.joblib")
        self.features = list(b["ProductionFeatureColumns"])
        self.home_positions = np.asarray(b["HomeFeaturePositions"], dtype=int)
        self.imputer = b["Preprocessing"]["Imputer"]
        self.scaler = b["Preprocessing"]["Scaler"]
        self.home, self.away = b["Models"]["HomePoisson"], b["Models"]["AwayPoisson"]
        self.max_goals = int(b["Scoreline"]["MaximumModelledGoals"])
        self.min_xg = float(b["Scoreline"]["MinimumExpectedGoals"])
        assert list(b["ProbabilityOrder"]) == ["H", "D", "A"]
        assert len(self.features) == 70 and len(self.home_positions) == 55

    def predict(self, features: pd.DataFrame) -> pd.DataFrame:
        raw = features[self.features].astype(float)
        assert not np.isinf(raw.to_numpy()).any()
        x = self.scaler.transform(self.imputer.transform(raw))
        lam_h = np.clip(self.home.predict(x[:, self.home_positions]), self.min_xg, None)
        lam_a = np.clip(self.away.predict(x), self.min_xg, None)
        goals = np.arange(self.max_goals + 1)
        grid = poisson.pmf(goals[None, :], lam_h[:, None])[:, :, None] * \
            poisson.pmf(goals[None, :], lam_a[:, None])[:, None, :]
        grid /= grid.sum(axis=(1, 2))[:, None, None]
        modal = [np.unravel_index(np.argmax(m), m.shape) for m in grid]
        out = pd.DataFrame({
            "HomeExpectedGoals": lam_h,
            "AwayExpectedGoals": lam_a,
            "Probability_H": [np.tril(m, -1).sum() for m in grid],
            "Probability_D": [np.trace(m) for m in grid],
            "Probability_A": [np.triu(m, 1).sum() for m in grid],
            "ModalHomeGoals": [int(i[0]) for i in modal],
            "ModalAwayGoals": [int(i[1]) for i in modal],
            "ModalScoreProbability": [float(m[i]) for m, i in zip(grid, modal)],
        }, index=features.index)
        assert np.allclose(out[PROBS].sum(axis=1), 1.0, atol=1e-10, rtol=0)
        return out


# ---------------------------------------------------------------- data
def load_schedule(path: Path = REFRESHED_SCHEDULE) -> pd.DataFrame:
    s = pd.read_csv(path, parse_dates=["Kickoff"])
    assert len(s) == 380 and s.FixtureNumber.is_unique
    return s.sort_values(["Kickoff", "FixtureNumber"], kind="mergesort").reset_index(drop=True)


def load_results(path: Path = LEDGER) -> pd.DataFrame:
    r = pd.read_csv(path, parse_dates=["ActualKickoff"])
    assert r.FixtureNumber.is_unique
    assert (outcome(r.FTHG, r.FTAG) == r.FTR).all(), "FTR disagrees with a score"
    return r.sort_values(["ActualKickoff", "FixtureNumber"], kind="mergesort").reset_index(drop=True)


def current_schedule() -> pd.DataFrame:
    """The latest kickoffs from the fixture feed. Kickoff is UK time and missing for a postponed match with no date."""
    names = pd.read_csv(ORIGINAL_SCHEDULE)[["FixtureNumber", "Season", "OfficialHomeTeam", "OfficialAwayTeam", "HomeTeam", "AwayTeam"]]
    latest = pd.read_csv(CURRENT_SCHEDULE)
    s = names.merge(latest[["FixtureNumber", "KickoffUTC"]], on="FixtureNumber", validate="one_to_one")
    assert len(s) == 380
    s["KickoffUTC"] = pd.to_datetime(s.KickoffUTC, utc=True, format="ISO8601")
    s["Kickoff"] = s.KickoffUTC.dt.tz_convert("Europe/London").dt.tz_localize(None)
    s["Matchweek"] = (s.FixtureNumber - 1) // 10 + 1
    return s


def outcome(home_goals, away_goals) -> np.ndarray:
    h, a = np.asarray(home_goals), np.asarray(away_goals)
    return np.select([h > a, h == a], ["H", "D"], default="A")


# ---------------------------------------------------------------- Elo
def _elo_step(ratings: dict, home: str, away: str, ftr: str) -> None:
    rh, ra = ratings.get(home, INITIAL_ELO), ratings.get(away, INITIAL_ELO)
    expected = 1.0 / (1.0 + 10.0 ** ((ra - (rh + ELO_HOME_ADVANTAGE)) / ELO_SCALE))
    change = ELO_K * ({"H": 1.0, "D": 0.5, "A": 0.0}[ftr] - expected)
    ratings[home], ratings[away] = rh + change, ra - change


def historical_elo(before: str | None = None) -> dict:
    h = pd.read_csv(HISTORY)
    h["Date"] = pd.to_datetime(h["Date"]).dt.normalize()
    assert len(h) == 4180
    h = h.sort_values("Date", kind="mergesort")
    if before:
        h = h[h.Date < pd.Timestamp(before)]
    ratings: dict = {}
    for r in h.itertuples(index=False):
        _elo_step(ratings, r.HomeTeam, r.AwayTeam, r.FTR)
    return ratings


# ---------------------------------------------------------------- features
def _form(rows: list) -> dict:
    """Five completed prior matches are required, as in training."""
    if len(rows) < 5:
        return dict.fromkeys(FORM, np.nan)
    last = rows[-5:]
    gf, ga = float(sum(r["gf"] for r in last)), float(sum(r["ga"] for r in last))
    return {"Points": float(sum(r["pts"] for r in last)), "GoalsFor": gf, "GoalsAgainst": ga,
            "GoalDifference": gf - ga, "WinRate": sum(r["pts"] == 3 for r in last) / 5}


def _bands(pos: float) -> dict:
    if np.isnan(pos):
        return dict.fromkeys(["Top4", "Top6", "TopHalf", "Bottom3"], np.nan)
    return {"Top4": float(pos <= 4), "Top6": float(pos <= 6),
            "TopHalf": float(pos <= 10), "Bottom3": float(pos >= 18)}


@dataclass
class Engine:
    results: pd.DataFrame
    teams: list
    start_elo: dict
    known_after: pd.Timedelta = KNOWN_AFTER

    def known(self, cutoff: pd.Timestamp) -> pd.DataFrame:
        """The only gate through which results reach any feature."""
        return self.results[self.results.ActualKickoff <= cutoff - self.known_after]

    def build(self, home: str, away: str, kickoff: pd.Timestamp, as_of: pd.Timestamp | None = None) -> dict:
        """Features for one fixture. as_of is the data cut-off; it can never be later than kickoff."""
        known = self.known(kickoff if as_of is None else min(as_of, kickoff))
        ratings = dict(self.start_elo)
        log = {t: [] for t in self.teams}
        for r in known.itertuples(index=False):
            _elo_step(ratings, r.HomeTeam, r.AwayTeam, r.FTR)
            for team, venue, gf, ga in ((r.HomeTeam, "Home", r.FTHG, r.FTAG),
                                        (r.AwayTeam, "Away", r.FTAG, r.FTHG)):
                log[team].append({"ko": r.ActualKickoff, "venue": venue, "gf": gf, "ga": ga,
                                  "pts": 3 if gf > ga else 1 if gf == ga else 0})

        table = {t: (sum(m["pts"] for m in v), sum(m["gf"] - m["ga"] for m in v),
                     sum(m["gf"] for m in v)) for t, v in log.items()}
        order = sorted(self.teams, key=lambda t: (-table[t][0], -table[t][1], -table[t][2], t))

        side = {}
        for name, team, venue in (("Home", home, "Home"), ("Away", away, "Away")):
            past = log[team]
            rest = float((kickoff.normalize() - past[-1]["ko"].normalize()).days) if past else np.nan
            pos = float(order.index(team) + 1) if len(known) else np.nan
            side[name] = {
                "EloBefore": float(ratings.get(team, INITIAL_ELO)),
                "form": _form(past),
                "venue": _form([m for m in past if m["venue"] == venue]),
                "RestDays": rest,
                "ShortRest3": np.nan if np.isnan(rest) else float(rest <= 3),
                "MatchesLast7Days": float(sum(m["ko"] >= kickoff - pd.Timedelta(days=7) for m in past)),
                "MatchesLast14Days": float(sum(m["ko"] >= kickoff - pd.Timedelta(days=14) for m in past)),
                "MatchWeek": float(len(past) + 1),
                "SeasonProgress": len(past) / 37.0,
                "PointsBefore": float(table[team][0]),
                "GoalDifferenceBefore": float(table[team][1]),
                "LeaguePosition": pos,
                "bands": _bands(pos),
            }
        h, a = side["Home"], side["Away"]
        f = {}
        for name, s in side.items():
            for k in ("EloBefore", "RestDays", "ShortRest3", "MatchesLast7Days", "MatchesLast14Days",
                      "MatchWeek", "SeasonProgress", "PointsBefore", "GoalDifferenceBefore", "LeaguePosition"):
                f[name + k] = s[k]
            for k in FORM:
                f[f"{name}Rolling{k}5"] = s["form"][k]
                f[f"{name}VenueRolling{k}5"] = s["venue"][k]
            for k, v in s["bands"].items():
                f[f"{name}{k}Before"] = v
        for k in FORM:
            f[f"{k}FormDifference5"] = h["form"][k] - a["form"][k]
            f[f"Venue{k}FormDifference5"] = h["venue"][k] - a["venue"][k]
        average = (h["SeasonProgress"] + a["SeasonProgress"]) / 2
        f.update({
            "EloDifference": h["EloBefore"] - a["EloBefore"],
            "RestDaysDifference": h["RestDays"] - a["RestDays"],
            "ShortRestDifference3": h["ShortRest3"] - a["ShortRest3"],
            "MatchesLast7DaysDifference": h["MatchesLast7Days"] - a["MatchesLast7Days"],
            "MatchesLast14DaysDifference": h["MatchesLast14Days"] - a["MatchesLast14Days"],
            "AverageSeasonProgress": average,
            "SeasonProgressDifference": h["SeasonProgress"] - a["SeasonProgress"],
            "MatchesPlayedDifference": h["MatchWeek"] - a["MatchWeek"],
            "SecondHalfSeason": float(average >= 0.5),
            "PointsDifference": h["PointsBefore"] - a["PointsBefore"],
            "PositionDifference": a["LeaguePosition"] - h["LeaguePosition"],
            "GoalDifferenceDifference": h["GoalDifferenceBefore"] - a["GoalDifferenceBefore"],
        })
        return f

    def feature_table(self, fixtures: pd.DataFrame, columns: list, as_of=None) -> pd.DataFrame:
        """as_of: None for the kickoff itself, a timestamp, or a function of kickoff."""
        rows = []
        for x in fixtures.itertuples(index=False):
            cutoff = as_of(x.Kickoff) if callable(as_of) else as_of
            cutoff = x.Kickoff if cutoff is None else min(cutoff, x.Kickoff)
            f = self.build(x.HomeTeam, x.AwayTeam, x.Kickoff, cutoff)
            assert set(f) == set(columns), set(f) ^ set(columns)
            known = self.known(cutoff)
            rows.append({"FixtureNumber": x.FixtureNumber, "Kickoff": x.Kickoff,
                         "KnowledgeCutoff": cutoff - self.known_after,
                         "ResultsAvailableBeforeFixture": len(known),
                         "LatestResultUsed": known.ActualKickoff.max() if len(known) else pd.NaT,
                         **{c: f[c] for c in columns}})
        return pd.DataFrame(rows)


def make_engine(results: pd.DataFrame, known_after: pd.Timedelta = KNOWN_AFTER) -> Engine:
    s = pd.read_csv(ORIGINAL_SCHEDULE)
    return Engine(results, sorted(set(s.HomeTeam) | set(s.AwayTeam)), historical_elo(), known_after)


# ---------------------------------------------------------------- forecasts
def confidence(row) -> str:
    """Presentation categories from notebook 11."""
    p = sorted(row[c] for c in PROBS)
    if p[2] >= 0.60 and p[2] - p[1] >= 0.25:
        return "Strong"
    return "Moderate" if p[2] >= 0.45 and p[2] - p[1] >= 0.12 else "Low"


def forecast(fixtures: pd.DataFrame, engine: Engine, model: FrozenModel, as_of=None):
    """Return (forecast table, 70-feature table) for the given fixtures."""
    fixtures = fixtures.reset_index(drop=True)
    feats = engine.feature_table(fixtures, model.features, as_of)
    out = pd.concat([fixtures[["FixtureNumber", "Season", "Kickoff", "OfficialHomeTeam", "OfficialAwayTeam",
                               "HomeTeam", "AwayTeam"]],
                     feats[["KnowledgeCutoff", "ResultsAvailableBeforeFixture", "LatestResultUsed"]],
                     model.predict(feats)], axis=1)
    p = out[PROBS].to_numpy()
    out["MostLikelyOutcome"] = [("H", "D", "A")[i] for i in p.argmax(axis=1)]
    out["MostLikelyOutcomeProbability"] = p.max(axis=1)
    out["ModelFavourite"] = [r.OfficialHomeTeam if r.MostLikelyOutcome == "H" else
                             r.OfficialAwayTeam if r.MostLikelyOutcome == "A" else "Draw" for r in out.itertuples()]
    out["Confidence"] = out.apply(confidence, axis=1)
    out["MissingFeaturesImputed"] = feats[model.features].isna().sum(axis=1)
    return out, feats[model.features]


def sha256_file(path: Path) -> str:
    """Hash with line endings normalised, so the value is the same on every platform."""
    return _sha256(Path(path).read_bytes().replace(b"\r\n", b"\n"))


def bundle_sha256() -> str:
    return _sha256((PRODUCTION / "production_model_bundle.joblib").read_bytes())
