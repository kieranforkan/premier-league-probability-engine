# 2026-27 evaluation protocol

Written and committed before any 2026-27 forecast was scored. After scoring, only genuine bugs may be fixed, and each fix must be reported with before and after numbers.

## What is frozen

The model bundle, imputer, scaler, 70 features and Elo settings (start 1500, K 20, home advantage 50). Nothing is refitted or recalibrated.

## Labels

- **LIVE**: fixtures 1-20. Probabilities are read from the two saved snapshots exactly as issued. They are never recomputed for scoring.
- **REPLAY**: fixtures 21-170. Generated now, from information that was available before each match. A replay is not a live prediction. The person running it already knows the results, even though the code does not use them.

## What counts as known

A result is known only if its actual kickoff was at least 150 minutes before the target's actual kickoff. The boundary is inclusive. The rule applies to Elo, form, rest, congestion, match number and the league table, through a single function (`Engine.known`). Notebook 11 used `ActualKickoff < kickoff`.

## Tests that must pass before scoring

1. Rebuild the saved forecasts for 1-10 with an empty ledger, and for 11-20 with results 1-10 and the original schedule. Features and probabilities must match the saved files to within 1e-8.
2. Truncation: for each fixture 21-170, delete every result not known at the cutoff. All 70 features must be identical.
3. Scramble: for each fixture 21-170, replace the target result and every other result not known at the cutoff with random scores, 5 seeds. All 70 features must be identical.
4. Control: run test 3 against the old rule. It must fail for the affected fixtures, or the test is not able to detect a leak.

If any of tests 1-3 fails, or the control does not, stop.

## Metrics

- Log loss: mean of -ln(probability given to the actual outcome). This is the headline metric.
- Multiclass Brier score: mean over matches of the summed squared error across H, D and A (0 to 2), as in notebook 06.
- Favourite hit rate: share of matches where the most likely outcome happened. Ties go to the first of H, D, A.
- Calibration: all three probabilities per match pooled, 10 equal-width bins, with the count in each bin.

LIVE, REPLAY and combined are always reported separately, with match counts.

## Comparisons

- Uniform: 1/3 each.
- Historical rates: H/D/A shares over the 4,180 matches from 2015-16 to 2025-26. No 2026-27 result is used. This is "the baseline" in the headline and the chart.
- Market: average closing odds (AvgCH, AvgCD, AvgCA), margin removed proportionally. Compared only on matches that have closing odds. Closing odds can contain later news, such as line-ups, than the model had.

## Uncertainty

95% percentile intervals from 10,000 paired bootstrap resamples of matches, seed 42, for model minus baseline and model minus market log loss. Negative means the model was better. A second version resamples whole matchweeks, because matches in the same week share information.

## Splits

Matchweeks 1-5 against 6 onwards; matches with a promoted club (Coventry, Hull, Ipswich) against the rest; and the existing Strong, Moderate and Low categories from notebook 11. Any group under 50 matches is flagged as a small sample.

## Best and worst calls

The three highest and three lowest probabilities given to what actually happened.

## Chart

Running mean log loss in kickoff order for the model, market and historical baseline, on matches that have closing odds, so all three lines cover the same matches. LIVE and REPLAY sections are marked.

## Next round

Each club's next unplayed fixture, using every result known when the forecast is generated. LIVE if generated before kickoff, otherwise REPLAY.
