"""Write the season research report and the results section of the README from the evaluation tables.

Every figure and every conditional sentence comes from the saved results. The
wording of a finding depends on whether its interval excludes zero.
"""
from __future__ import annotations

import json
import re
import sys

import numpy as np
import pandas as pd

from season_engine import EVALUATION, ROOT, current_schedule

sys.path.insert(0, str(ROOT / "prospective"))
from ledger import Ledger  # noqa: E402

REPORT = ROOT / "reports" / "2026_27_season_report.md"
README = ROOT / "README.md"
UPDATES = ROOT / "docs" / "weekly_updates"
START, END = "<!-- season-results:start -->", "<!-- season-results:end -->"
STATEMENT = ("The model remains frozen, with all remaining fixtures evaluated prospectively throughout the 2026/27 season. "
             "Forecasts are recorded before kick-off, with performance assessed weekly against historical benchmarks and "
             "bookmaker closing probabilities.")
SMALL = 50
SETS = ("Prospective", "Retrospective", "Combined")


def num(x, places=3, sign=False):
    if x is None or pd.isna(x):
        return "–"
    x = round(float(x), places) + 0.0
    return (f"{x:+.{places}f}" if sign else f"{x:.{places}f}").replace("-", "−")


def day(x):
    t = pd.Timestamp(x)
    return f"{t.day} {t:%B %Y}"


def table(header, rows):
    align = ["---"] + ["---:"] * (len(header) - 1)
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in (header, align, *rows))


def gap(r, b):
    """(low, high, basis) of the preferred interval: by matchweek where available."""
    if pd.notna(r.get(f"Gap_{b}_WeekLow")):
        return r[f"Gap_{b}_WeekLow"], r[f"Gap_{b}_WeekHigh"], "matchweek"
    return r.get(f"Gap_{b}_Low"), r.get(f"Gap_{b}_High"), "match"


def verdict(r, b, benchmark):
    g, (lo, hi, _) = r[f"Gap_{b}"], gap(r, b)
    side = "lower" if g < 0 else "higher"
    size = f"The model's log loss is {num(abs(g))} {side} than {benchmark} (95% interval {num(lo, sign=True)} to {num(hi, sign=True)})"
    if pd.isna(lo) or lo <= 0 <= hi:
        return f"{size}, a difference this sample cannot distinguish from zero."
    return f"{size}. The interval excludes zero, which is a preliminary finding until the end-of-season test."


class Results:
    def __init__(self):
        read = lambda n: pd.read_csv(EVALUATION / f"{n}.csv")
        self.info = json.loads((EVALUATION / "run_info.json").read_text())
        self.sets = {r["Set"]: r for r in read("summary").to_dict("records")}
        self.cohorts, self.splits, self.weeks = read("cohorts"), read("splits"), read("weekly_performance")
        self.run, self.calls, self.outcomes, self.history = (read(n) for n in (
            "running_performance", "best_and_worst_calls", "outcome_calibration", "weekly_history"))
        self.scored = read("scored_fixtures")


def headline_table(x):
    rows = []
    for s in SETS:
        r = x.sets[s]
        rows.append([f"**{s}**", r["Matches"], num(r["LL_Model"]), num(r["LL_Historical"]), int(r["Matches_Closing"]),
                     num(r.get("LL_ModelOnClosing")), num(r.get("LL_Closing"))])
    return table(["Evaluation", "Matches", "Model", "Historical rates", "With closing odds", "Model", "Closing market"], rows)


def key_findings(x):
    p, r, c = (x.sets[s] for s in SETS)
    lead, name = (p, "prospective forecasts") if p["Matches"] >= SMALL else (c, "combined season")
    out = [f"- **Against historical rates ({name}).** {verdict(lead, 'Historical', 'that of historical home, draw and away rates')}",
           f"- **Against the closing market ({name}).** {verdict(lead, 'Closing', 'that of the closing market')}"]
    if p["Matches"] < SMALL:
        lo, hi, _ = gap(p, "Closing")
        out.append(f"- **Prospective record.** {p['Matches']} forecasts have been scored. Their log loss is {num(p['LL_Model'])}, against "
                   f"{num(p['LL_Closing'])} for the closing market on {int(p['Matches_Closing'])} matches. The interval for the difference runs from "
                   f"{num(lo, sign=True)} to {num(hi, sign=True)}, so the sample is too small to support a conclusion.")
    else:
        out.append(f"- **Retrospective record.** Log loss is {num(r['LL_Model'])} over {r['Matches']} matches, against {num(r['LL_Historical'])} for historical rates.")
    d = x.outcomes[(x.outcomes.Set == "Combined") & (x.outcomes.Forecaster == "Model")].set_index("Outcome")
    off = [o for o in d.index if not d.Low[o] <= d.MeanForecast[o] <= d.High[o]]
    draw = d.loc["Draw"]
    text = (f"Draws account for {draw.ObservedRate:.1%} of matches, against an average forecast of {draw.MeanForecast:.1%} "
            f"and a historical rate of {x.info['HistoricalRates_HDA'][1]:.1%}.")
    out.append(f"- **Calibration.** {text} " + ("Average forecasts for every outcome lie within the 95% interval for its observed frequency."
               if not off else f"The average forecast lies outside the 95% interval for: {', '.join(o.lower() for o in off)}."))
    last = x.run.iloc[-1]
    if pd.notna(last.RollingModel):
        ahead = "ahead of" if last.RollingModel < last.RollingClosing else "behind"
        out.append(f"- **Recent form.** Over the latest 50 matches with closing odds the model's log loss is {num(last.RollingModel)}, {ahead} the "
                   f"market's {num(last.RollingClosing)}. Rolling figures are descriptive and are not evidence of a change in performance.")
    return "\n".join(out)


def performance(x):
    head = ["Measure", *SETS]
    row = lambda label, f: [label, *[f(x.sets[s]) for s in SETS]]
    pct = lambda v: "–" if v is None or pd.isna(v) else f"{100 * v:.1f}%"
    rows = [row("Matches", lambda r: r["Matches"]), row("Log loss, model", lambda r: num(r["LL_Model"])),
            row("Log loss, historical rates", lambda r: num(r["LL_Historical"])),
            row("Brier score, model", lambda r: num(r["Brier_Model"])), row("Brier score, historical rates", lambda r: num(r["Brier_Historical"])),
            row("Accuracy, model", lambda r: pct(r["Hit_Model"])), row("Accuracy, always home win", lambda r: pct(r["Hit_Historical"])),
            row("Improvement over historical rates", lambda r: f"{num(-r['Percent_Historical'], 1)}%")]
    out = [table(head, rows)]
    for b, name in (("Closing", "closing market"), ("Opening", "opening market")):
        if not any(x.sets[s].get(f"Matches_{b}", 0) for s in SETS):
            continue
        extra = ["Opening prices are the early average odds recorded ahead of closing. They are not the first prices offered."] if b == "Opening" else []
        rows = [row(f"Matches with {b.lower()} odds", lambda r: int(r[f"Matches_{b}"])),
                row("Log loss, model", lambda r: num(r.get(f"LL_ModelOn{b}"))), row(f"Log loss, {name}", lambda r: num(r.get(f"LL_{b}"))),
                row("Brier score, model", lambda r: num(r.get(f"Brier_ModelOn{b}"))), row(f"Brier score, {name}", lambda r: num(r.get(f"Brier_{b}"))),
                row("Accuracy, model", lambda r: pct(r.get(f"Hit_ModelOn{b}"))), row(f"Accuracy, {name}", lambda r: pct(r.get(f"Hit_{b}"))),
                row("Model's log loss against the market", lambda r: f"{num(r.get(f'Percent_{b}'), 1, True)}%" if pd.notna(r.get(f"Percent_{b}")) else "–"),
                row("Share of historical-to-market gap closed", lambda r: "–" if pd.isna(r.get(f"GapClosed_{b}")) else f"{r[f'GapClosed_{b}']:.0f}%")]
        out += [f"### {name.capitalize()}, same matches", *extra, table(head, rows)]
    c = x.sets["Combined"]
    if pd.notna(c.get("GapClosed_Closing_Low")):
        out.append(f"The share of the gap closed is a ratio of two small differences and is imprecise. For the combined season its 95% interval "
                   f"runs from {c['GapClosed_Closing_Low']:.0f}% to {c['GapClosed_Closing_High']:.0f}%. It is not reported below {SMALL} matches.")
    return "\n\n".join(out)


def significance(x):
    rows = []
    for b, name in (("Historical", "Historical rates"), ("Opening", "Opening market"), ("Closing", "Closing market")):
        for s in SETS:
            r = x.sets[s]
            if not r.get(f"Matches_{b}") or pd.isna(r.get(f"Gap_{b}_Low")):
                continue
            week = pd.notna(r.get(f"Gap_{b}_WeekLow"))
            rows.append([f"{name}, {s.lower()}", int(r[f"Matches_{b}"]), num(r[f"Gap_{b}"], sign=True),
                         f"{num(r[f'Gap_{b}_Low'], sign=True)} to {num(r[f'Gap_{b}_High'], sign=True)}",
                         f"{num(r[f'Gap_{b}_WeekLow'], sign=True)} to {num(r[f'Gap_{b}_WeekHigh'], sign=True)}" if week else "–", num(r[f"Gap_{b}_P"], 2)])
    c = x.sets["Combined"]
    sd, remaining = c["Gap_Closing_SD"], x.info["MatchesInSeason"] - x.sets["Retrospective"]["Matches"]
    half = lambda n: 1.96 * sd / np.sqrt(n)
    return "\n\n".join([
        "Differences are model minus benchmark, so a negative figure favours the model.",
        table(["Comparison", "Matches", "Mean difference", "95% interval, by match", "95% interval, by matchweek", "p-value"], rows),
        f"**What the season can show.** Match-level differences against the closing market have a standard deviation of {num(sd, 2)}. "
        f"With {remaining} prospective matches by the end of the season, the interval would extend about ±{num(half(remaining))} around the estimate. "
        f"Over the full {x.info['MatchesInSeason']} matches it would be about ±{num(half(x.info['MatchesInSeason']))}. "
        "The historical gap to Pinnacle closing prices was 0.033 per match, so a gap of that size would probably be detected, while one of 0.01 would not."])


def weekly_section(x):
    w = x.weeks.tail(8).iloc[::-1]
    rows = [[day(r.WeekEnding), r.Matches, r.Prospective, num(r.WeekModel), num(r.WeekHistorical),
             f"{num(r.WeekModelOnClosing)} / {num(r.WeekClosing)} ({r.WeekMatchesWithClosing})" if r.WeekMatchesWithClosing else "–",
             num(r.CumulativeModelOnClosing), num(r.CumulativeClosing)] for r in w.itertuples()]
    text = [table(["Week ending", "Matches", "Prospective", "Model", "Historical rates", "Model / market (matches)", "Cumulative model", "Cumulative market"], rows),
            "Market columns use only matches with closing odds. Odds for the latest week are often added after the weekly update."]
    if len(x.history) > 1:
        a, b = x.history.iloc[-2], x.history.iloc[-1]
        change = b.Combined_Gap_Closing - a.Combined_Gap_Closing
        if pd.notna(change):
            word = "unchanged" if abs(change) < 0.0005 else "narrowed" if abs(b.Combined_Gap_Closing) < abs(a.Combined_Gap_Closing) else "widened"
            text.append(f"Since {day(a.ReportDate)}, the combined difference from the closing market has {'been ' if word == 'unchanged' else ''}{word}: "
                        f"{num(a.Combined_Gap_Closing, sign=True)} to {num(b.Combined_Gap_Closing, sign=True)}.")
    return "\n\n".join(text)


def calls(x):
    rows = [[r.Call, f"{r.HomeTeam} {r.FTHG}–{r.FTAG} {r.AwayTeam}", r.Evaluation, f"{r.ProbabilityOfResult:.1%}",
             "–" if pd.isna(r.Closing_H) else f"{ {'H': r.Closing_H, 'D': r.Closing_D, 'A': r.Closing_A}['H' if r.FTHG > r.FTAG else 'D' if r.FTHG == r.FTAG else 'A']:.1%}"]
            for r in x.calls.itertuples()]
    return table(["Forecast", "Match", "Evaluation", "Model probability of the result", "Closing market"], rows)


def splits(x):
    rows = [[r.Split, r.Matches, r.Prospective, num(r.LL_Model), num(r.LL_Historical), num(r.Gap_Closing, sign=True),
             "–" if pd.isna(r.get("Gap_Closing_Low")) else f"{num(r.Gap_Closing_Low, sign=True)} to {num(r.Gap_Closing_High, sign=True)}",
             "Small sample" if r.SmallSample else ""] for _, r in x.splits.iterrows()]
    return table(["Group", "Matches", "Prospective", "Model", "Historical rates", "Difference from market", "95% interval", ""], rows)


def limitations(x):
    p, i = x.sets["Prospective"], x.info
    out = []
    if p["Matches"] < SMALL:
        out.append(f"Only {p['Matches']} of the {i['MatchesPlayed']} evaluated forecasts are prospective. Most of the evidence is retrospective.")
    if i["MissedFixtures"]:
        out.append(f"{len(i['MissedFixtures'])} fixture(s) kicked off without a prospective forecast and are counted as retrospective: "
                   f"numbers {', '.join(map(str, i['MissedFixtures']))}.")
    h = i["HorizonCheck"]
    out += [f"Prospective forecasts use information available about a day before kick-off, retrospective ones information available 150 minutes before. "
            f"Moving the retrospective cut-off back 24 hours changes log loss from {num(h['LogLossAtKickoffCutoff'], 4)} to {num(h['LogLossAt24HourCutoff'], 4)}, "
            "so the two are broadly comparable.",
            "Closing odds can reflect line-ups and other late information that the model does not have.",
            "The model has no direct information on injuries, transfers, managers, or cup and European fixtures.",
            "Early-season form inputs are filled with training medians: at least 30 of the 70 inputs in matchweeks 1–5, and 15 in matchweeks 6–10.",
            "The longer record favours the market. In walk-forward tests over the previous six seasons the same design trailed the average closing market by about 0.032 per match, "
            "so a near tie this season should be read in that light.",
            "In those tests, simpler benchmarks (Elo ratings alone, and Dixon-Coles) scored slightly better than the 70-feature model, and the model's strongest probabilities were somewhat too high.",
            "The historical walk-forward result of 0.985 may be slightly optimistic, because one of its five seasons was also used to choose regularisation strengths.",
            "Results are inspected weekly. The confirmatory test against the market is run once, at the end of the season.",
            "No betting returns are evaluated here, and nothing in this report demonstrates a profitable strategy."]
    closing = x.sets["Combined"]
    lacking = closing["Matches"] - int(closing["Matches_Closing"])
    if lacking:
        numbers = ", ".join(map(str, sorted(x.scored[x.scored.LL_Closing.isna()].FixtureNumber)))
        out.insert(1, f"{lacking} of the {closing['Matches']} matches do not yet have closing odds and are left out of market comparisons: fixture numbers {numbers}.")
    if not closing.get("Matches_Opening"):
        out.append("Opening-market prices have not yet been added, so only the closing-market comparison is shown.")
    return "\n".join(f"- {t}" for t in out)


def build(x):
    i, img = x.info, lambda n, alt: f"![{alt}](../outputs/evaluation/2026_27/figures/{n}.png)"
    issued, waiting = i["ProspectiveForecastsIssued"], i["ProspectiveForecastsAwaitingResult"]
    return f"""# Premier League Probability Engine: 2026–27 season evaluation

**Kieran Forkan** · Results to {day(i['LatestMatch'])} · Updated {day(i['ReportDate'])}

{STATEMENT}

This report asks how much of the closing market's accuracy a frozen, interpretable model can match using public results alone. {i['MatchesPlayed']} of {i['MatchesInSeason']} matches have been evaluated: {x.sets['Prospective']['Matches']} prospectively and {x.sets['Retrospective']['Matches']} retrospectively. {issued} prospective forecasts have been issued in total{f", of which {waiting} await a result" if waiting else ""}.

## Key findings

{key_findings(x)}

## Headline results

Mean log loss. Lower is better.

{headline_table(x)}

{img('live_vs_retrospective', 'Log loss by evaluation type')}

**Prospective** forecasts were issued before kick-off and are scored exactly as issued. **Retrospective** forecasts were generated afterwards by walking the frozen model forward through the season, using only information available before each match. They test the method, but they are not predictions.

{img('season_progress', 'Season progress')}

## Performance in detail

{performance(x)}

{img('cumulative_log_loss', 'Cumulative log loss for the model, closing market and historical rates')}

## Statistical significance

{significance(x)}

{img('statistical_uncertainty', 'Differences with 95% intervals')}

{img('model_vs_market', 'Cumulative difference between model and market')}

## Weekly results and recent trend

{weekly_section(x)}

{img('rolling_performance', 'Rolling 50-match log loss')}

## Calibration

A calibrated forecaster's 30% outcomes happen about 30% of the time.

{img('calibration', 'Calibration of the model and closing market')}

## Where the model does better and worse

{splits(x)}

### Best and worst forecasts

{calls(x)}

## Limitations

{limitations(x)}

## Method

The evaluation rules are set out in the [prospective evaluation](../docs/prospective_evaluation.md) document, and the checks for look-ahead bias are in the [validation summary](../docs/validation_summary.md). The method for the retrospective forecasts is in the [original protocol](../docs/evaluation_protocol_2026_27.md). All scored forecasts are in [`scored_fixtures.csv`](../outputs/evaluation/2026_27/scored_fixtures.csv).
"""


def readme_section(x):
    i = x.info
    return f"""{START}
# 2026–27 Season Evaluation

{STATEMENT}

{i['MatchesPlayed']} of {i['MatchesInSeason']} matches evaluated, to {day(i['LatestMatch'])}. Mean log loss, lower is better:

{headline_table(x)}

{key_findings(x)}

![Cumulative log loss](outputs/evaluation/2026_27/figures/cumulative_log_loss.png)

Prospective forecasts were issued before kick-off. Retrospective forecasts were generated afterwards from information available before each match, and are not predictions. Full results are in the [season report](reports/2026_27_season_report.md), the rules are in [prospective evaluation](docs/prospective_evaluation.md), and the tests and limitations are in the [validation summary](docs/validation_summary.md).
{END}"""


def weekly_update(x):
    """A short dated record of the prospective forecasts. An existing update is never rewritten."""
    date = pd.Timestamp(x.info["ReportDate"])
    path = UPDATES / f"{date:%Y-%m-%d}.md"
    if path.exists():
        return
    p, s = x.sets["Prospective"], x.scored[x.scored.Evaluation == "Prospective"]
    lo, hi, basis = gap(p, "Closing")
    lines = [f"# Weekly update, {day(date)}", "", "Forecasts recorded before kick-off only. Backtested replays are not included.", "",
             table(["Live record", ""], [["Forecasts scored", p["Matches"]], ["Model log loss", num(p["LL_Model"], 4)], ["Historical rates", num(p["LL_Historical"], 4)],
                                         ["Matches with closing odds", int(p["Matches_Closing"])], ["Model on those matches", num(p["LL_ModelOnClosing"], 4)],
                                         ["Closing market", num(p["LL_Closing"], 4)],
                                         ["Model minus market", f"{num(p['Gap_Closing'], 4, True)} (95% interval {num(lo, sign=True)} to {num(hi, sign=True)}, by {basis})"]]),
             "", "Lower log loss is better. These are interim figures. The formal comparison is made once, at the end of the season.", ""]
    recent = s[pd.to_datetime(s.ActualKickoff) >= date - pd.Timedelta(days=7)]
    if len(recent):
        lines += ["## Results this week", "", table(["Match", "Score", "Probability given to the result"],
                  [[f"{r.HomeTeam} v {r.AwayTeam}", f"{r.FTHG}–{r.FTAG}", f"{r.ProbabilityOfResult:.0%}"] for r in recent.itertuples()]), ""]
    played = set(x.scored.FixtureNumber)
    coming = {r["fixture"]: r for r in Ledger("live").read() if r["fixture"] not in played}
    if coming:
        order = current_schedule().set_index("FixtureNumber").KickoffUTC
        rows = [[f"{r['home']} v {r['away']}", *(f"{r['probabilities'][o]:.0%}" for o in "HDA")] for n, r in sorted(coming.items(), key=lambda i: (order[i[0]], i[0]))]
        lines += ["## Forecasts already recorded", "", table(["Match", "Home", "Draw", "Away"], rows), ""]
    missed = x.info["MissedFixtures"]
    lines += [f"Fixtures missed since live recording resumed: {', '.join(map(str, missed)) if missed else 'none'}.", ""]
    UPDATES.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    x = Results()
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(build(x), encoding="utf-8")
    text = README.read_text(encoding="utf-8")
    assert text.count(START) == text.count(END) == 1, "README markers are missing"
    weekly_update(x)
    README.write_text(re.sub(f"{START}.*?{END}", lambda _: readme_section(x), text, flags=re.S), encoding="utf-8")


if __name__ == "__main__":
    main()
