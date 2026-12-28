# Methodology and validation summary

Position at 28 December 2026, after 170 of 380 matches.

## Research question

How good are the probabilities from a model frozen before the season, compared with simple baselines and with the betting market?

## Forecast types

| Type | Fixtures | How it was made |
|---|---|---|
| **Prospective (LIVE)** | 1-20 | Saved before kick-off and scored exactly as issued |
| **Retrospective (REPLAY)** | 21-170 | Generated on 28 December 2026 by the same frozen model, using only information available before each match |

Replays are a chronological backtest, not live predictions, and are always reported separately. From fixture 171 onwards, forecasts are again recorded before kick-off.

## Evaluation method

- Log loss is the main measure, supported by the Brier score, hit rate and calibration.
- Baseline: home, draw and away rates from 2015-16 to 2025-26.
- Market: average closing odds with the margin removed proportionally, on the same matches. Closing odds can include later news than the model has.
- The method was committed to [`evaluation_protocol_2026_27.md`](evaluation_protocol_2026_27.md) before scoring.

## Look-ahead bias testing

A result counts as known only if it kicked off at least 150 minutes before the match being forecast.

| Test | Outcome |
|---|---|
| Rebuild the 20 saved live forecasts | Exact match |
| Delete every result not yet known, for 150 replays | No feature changed |
| Replace those results with random scores | No feature changed |
| Run the random-score test on an earlier, looser rule | Leak detected, so the test works |
| Rebuild the replays with the original notebook code | Exact match on all 70 features |
| Refit the model from its training data | Frozen model reproduced, with no 2026-27 data in it |

No look-ahead bias was found in the 2026-27 forecasts.

## Results

| Set | Matches | Model | Market | Gap | 95% interval |
|---|---:|---:|---:|---:|---|
| Prospective | 20 | 1.0002 | 0.9759 | +0.024 | -0.075 to +0.113 |
| Retrospective | 140 | 1.0386 | 1.0384 | +0.000 | -0.031 to +0.031 |
| Combined | 160 | 1.0338 | 1.0306 | +0.003 | -0.027 to +0.032 |

Lower log loss is better, and a positive gap means the market was better. Ten further matches had no closing odds at the time.

Over all 170 matches the model scored 1.0355, against 1.0900 for the baseline. That lead is 0.054, with a 95% interval of 0.007 to 0.101.

## What this does and does not show

- The model has skill beyond a simple baseline.
- **It has not been shown to match the market.** The difference this season is too small, and the sample too short, to separate the two in either direction.
- There is no evidence of a betting edge.

## Material limitations

- **Small sample.** Only 20 of the 170 forecasts were prospective.
- **The longer record favours the market.** In walk-forward tests over the previous six seasons, the same design trailed the average closing market by about 0.032. This season's near tie should be read in that light.
- **Complexity.** In those tests, simpler benchmarks (Elo ratings alone, and Dixon-Coles) scored slightly better than the 70-feature model. They will be tested separately. The frozen model will not change this season.
- **Overconfidence.** Over the same period, the model's strongest probabilities were somewhat too high.
- **Historical figure.** The 0.9850 walk-forward log loss is mildly optimistic, because some of those seasons also informed model choices. It was also measured with slightly different home-goals settings from the deployed model.
- **Missing inputs.** The model does not use line-ups, injuries, transfers, cup matches or shot data.
- **Timestamps.** The first 20 forecasts are dated by repository commits. From 28 December 2026 every forecast is also kept in a hash-chained record.

## Ongoing evaluation

See the [season report](../reports/2026_27_season_report.md), [`prospective_evaluation.md`](prospective_evaluation.md) and the [weekly updates](weekly_updates/).
