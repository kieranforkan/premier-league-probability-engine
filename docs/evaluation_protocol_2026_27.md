# 2026–27 evaluation protocol

This document fixes how the frozen model is evaluated during 2026–27. Sections 1 to 6 were settled on 28 December 2026 before the retrospective forecasts were first scored. Section 7 onwards was settled the same day, after that scoring but before any fixture from number 171 onwards had kicked off. After that, only genuine errors may be corrected, and each correction is recorded in section 11 with figures before and after.

## 1. What is frozen

The fitted Poisson models, imputer, scaler, 70 features and Elo settings (start 1500, K 20, home advantage 50). Nothing is refitted, recalibrated or tuned on 2026–27 results.

## 2. Two kinds of forecast

| Evaluation | Cohort | Fixtures | Definition |
|---|---|---|---|
| **Prospective** | Original live | 1–20 | Saved on 9 and 28 August 2026, before kick-off. Scored exactly as issued. |
| **Prospective** | 24-hour | 171 onwards | Issued about 24 hours before kick-off under section 7. Scored exactly as issued. |
| **Retrospective** | Walk-forward | 21–170 | Generated on 28 December 2026 from information available before each match. |
| **Retrospective** | Missed | Any | A fixture from 171 onwards with no valid forecast issued before kick-off. |

A retrospective forecast is never described as prospective or live. The code cannot see the result, but the result was already known when the forecast was made. Prospective, retrospective and combined figures are always reported separately, with match counts.

## 3. What counts as known

A result is known only if its kick-off was at least 150 minutes before the data cut-off. The cut-off is kick-off for retrospective forecasts and the moment of issue for prospective ones. The rule applies to Elo, form, rest, congestion, match number and the league table, through a single function (`Engine.known`).

## 4. Leakage tests

1. **Reproduction.** Rebuild the forecasts saved in August. Features and probabilities must match within 1e-8.
2. **Truncation.** Delete every result not known at the cut-off. All 70 features must be unchanged.
3. **Scramble.** Replace those results with random scores. All 70 features must be unchanged.
4. **Control.** Repeat the scramble test on the original rule, which it must be able to fail.

Tests 2 and 3 are run with the cut-off at kick-off and 24 hours before it.

## 5. Metrics

- **Log loss**, the primary metric: mean of −ln(probability given to the actual outcome).
- **Brier score**: mean summed squared error across home, draw and away (0 to 2).
- **Accuracy**: share of matches in which the most likely outcome occurred.
- **Calibration**: home, draw and away probabilities pooled into ten equal-width bins, with counts and 95% Wilson intervals, and mean forecast against observed frequency for each outcome.

## 6. Benchmarks

- **Historical rates**: home, draw and away shares over the 4,180 matches from 2015–16 to 2025–26. No 2026–27 result is used.
- **Closing market**: average closing odds from football-data.co.uk, with the margin removed proportionally.
- **Opening market**: the average odds football-data.co.uk collects ahead of the closing prices. These are early prices, not the first prices offered, and are labelled as such.

Market comparisons use only matches with the relevant odds, and the model is always scored on the same matches. Closing odds can reflect later information, such as line-ups, than the model had.

Derived measures:

- Improvement over historical rates = (historical − model) / historical.
- Difference against the market = (model − market) / market.
- Share of the gap closed = (historical − model) / (historical − market). This ratio is unstable when the denominator is small, so it carries an interval and is not reported below 50 matches.

## 7. Prospective forecasts from fixture 171

- A forecast is issued once kick-off is no more than 24.5 hours away. The aim is a lead time of about 24 hours.
- Each forecast records its time of issue, scheduled kick-off, data cut-off, results used, model version, and the hashes of the model file and results ledger.
- Forecasts are added to `outputs/forecasts/2026_27/prospective/forecast_log.csv`. Each row contains the hash of the row before it, and earlier rows are never changed.
- If a club has an earlier match without a recorded result, its forecast waits until that result is in, or until three hours before kick-off.
- An additional forecast may be issued earlier as a safeguard. A forecast issued more than 26 hours ahead does not replace the 24-hour one.
- **The forecast of record is the last one issued before kick-off.** This rule does not depend on the result.

## 8. Postponed, rescheduled and missed fixtures

- Prospective status is always checked against the actual kick-off time: the forecast must have been issued before it.
- A forecast stays valid if the match kicks off within 24 hours of the time it was issued for. A later or earlier rearrangement requires a new forecast. The old one stays in the log and is not scored.
- A postponed match with no new date is not forecast until one is confirmed.
- A match that kicks off without a valid forecast is recorded as missed. Any forecast made for it afterwards is retrospective.

## 9. Statistical inference

- The quantity of interest is the mean paired difference in log loss, model minus benchmark. Negative favours the model.
- Intervals are 95% percentile intervals from 10,000 bootstrap resamples (seed 42), by match and by whole matchweek. Matches in the same week share information, so the matchweek version is the more cautious one.
- A two-sided paired t-test is reported alongside.
- **Primary end-of-season test:** model against closing market, all prospective forecasts with closing odds, using the matchweek interval.
- **Secondary:** model against historical rates, and both comparisons on the combined season.
- Figures are examined every week, so an interval that happens to exclude zero in one week is weaker evidence than it appears. Weekly results are descriptive, and a significant weekly result is preliminary, not confirmatory. The confirmatory test is run once, at the end of the season.
- The final report goes ahead even if some closing odds are still unavailable. The market comparison then uses the matches that have them, and the report states how many are missing and which.
- The market is described as beaten only if the primary interval lies wholly below zero.

## 10. Rolling performance and robustness

- Rolling figures use the latest 50 matches in kick-off order.
- Splits: matchweeks 1–5 against the rest, matches with a promoted club against the rest, and forecast confidence. Groups under 50 matches are flagged as small.
- Horizon check: the retrospective forecasts are rescored with the data cut-off moved 24 hours earlier, to test whether prospective and retrospective figures are comparable.

## 11. Corrections

None.
