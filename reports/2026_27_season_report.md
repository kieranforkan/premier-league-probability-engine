# Premier League Probability Engine: 2026–27 season evaluation

**Kieran Forkan** · Results to 27 December 2026 · Updated 28 December 2026

The model remains frozen, with all remaining fixtures evaluated prospectively throughout the 2026/27 season. Forecasts are recorded before kick-off, with performance assessed weekly against historical benchmarks and bookmaker closing probabilities.

This report asks how much of the closing market's accuracy a frozen, interpretable model can match using public results alone. 170 of 380 matches have been evaluated: 20 prospectively and 150 retrospectively. 30 prospective forecasts have been issued in total, of which 10 await a result.

## Key findings

- **Against historical rates (combined season).** The model's log loss is 0.054 lower than that of historical home, draw and away rates (95% interval −0.098 to −0.008). The interval excludes zero, which is a preliminary finding until the end-of-season test.
- **Against the closing market (combined season).** The model's log loss is 0.003 higher than that of the closing market (95% interval −0.024 to +0.033), a difference this sample cannot distinguish from zero.
- **Prospective record.** 20 forecasts have been scored. Their log loss is 1.000, against 0.976 for the closing market on 20 matches. The interval for the difference runs from −0.078 to +0.114, so the sample is too small to support a conclusion.
- **Calibration.** Draws account for 29.4% of matches, against an average forecast of 23.3% and a historical rate of 23.7%. Average forecasts for every outcome lie within the 95% interval for its observed frequency.
- **Recent form.** Over the latest 50 matches with closing odds the model's log loss is 1.019, ahead of the market's 1.045. Rolling figures are descriptive and are not evidence of a change in performance.

## Headline results

Mean log loss. Lower is better.

| Evaluation | Matches | Model | Historical rates | With closing odds | Model | Closing market |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Prospective** | 20 | 1.000 | 1.037 | 20 | 1.000 | 0.976 |
| **Retrospective** | 150 | 1.040 | 1.097 | 140 | 1.039 | 1.038 |
| **Combined** | 170 | 1.036 | 1.090 | 160 | 1.034 | 1.031 |

![Log loss by evaluation type](../outputs/evaluation/2026_27/figures/live_vs_retrospective.png)

**Prospective** forecasts were issued before kick-off and are scored exactly as issued. **Retrospective** forecasts were generated afterwards by walking the frozen model forward through the season, using only information available before each match. They test the method, but they are not predictions.

![Season progress](../outputs/evaluation/2026_27/figures/season_progress.png)

## Performance in detail

| Measure | Prospective | Retrospective | Combined |
| --- | ---: | ---: | ---: |
| Matches | 20 | 150 | 170 |
| Log loss, model | 1.000 | 1.040 | 1.036 |
| Log loss, historical rates | 1.037 | 1.097 | 1.090 |
| Brier score, model | 0.597 | 0.628 | 0.624 |
| Brier score, historical rates | 0.625 | 0.664 | 0.659 |
| Accuracy, model | 45.0% | 47.3% | 47.1% |
| Accuracy, always home win | 50.0% | 41.3% | 42.4% |
| Improvement over historical rates | 3.5% | 5.2% | 5.0% |

### Closing market, same matches

| Measure | Prospective | Retrospective | Combined |
| --- | ---: | ---: | ---: |
| Matches with closing odds | 20 | 140 | 160 |
| Log loss, model | 1.000 | 1.039 | 1.034 |
| Log loss, closing market | 0.976 | 1.038 | 1.031 |
| Brier score, model | 0.597 | 0.626 | 0.622 |
| Brier score, closing market | 0.574 | 0.625 | 0.619 |
| Accuracy, model | 45.0% | 47.1% | 46.9% |
| Accuracy, closing market | 55.0% | 46.4% | 47.5% |
| Model's log loss against the market | +2.5% | +0.0% | +0.3% |
| Share of historical-to-market gap closed | – | 100% | 94% |

### Opening market, same matches

Opening prices are the early average odds recorded ahead of closing. They are not the first prices offered.

| Measure | Prospective | Retrospective | Combined |
| --- | ---: | ---: | ---: |
| Matches with opening odds | 20 | 140 | 160 |
| Log loss, model | 1.000 | 1.039 | 1.034 |
| Log loss, opening market | 0.981 | 1.039 | 1.031 |
| Brier score, model | 0.597 | 0.626 | 0.622 |
| Brier score, opening market | 0.578 | 0.626 | 0.620 |
| Accuracy, model | 45.0% | 47.1% | 46.9% |
| Accuracy, opening market | 55.0% | 46.4% | 47.5% |
| Model's log loss against the market | +2.0% | +0.0% | +0.2% |
| Share of historical-to-market gap closed | – | 100% | 96% |

The share of the gap closed is a ratio of two small differences and is imprecise. For the combined season its 95% interval runs from 35% to 193%. It is not reported below 50 matches.

![Cumulative log loss for the model, closing market and historical rates](../outputs/evaluation/2026_27/figures/cumulative_log_loss.png)

## Statistical significance

Differences are model minus benchmark, so a negative figure favours the model.

| Comparison | Matches | Mean difference | 95% interval, by match | 95% interval, by matchweek | p-value |
| --- | ---: | ---: | ---: | ---: | ---: |
| Historical rates, prospective | 20 | −0.037 | −0.188 to +0.123 | – | 0.66 |
| Historical rates, retrospective | 150 | −0.057 | −0.105 to −0.006 | −0.103 to −0.010 | 0.03 |
| Historical rates, combined | 170 | −0.054 | −0.101 to −0.007 | −0.098 to −0.008 | 0.03 |
| Opening market, prospective | 20 | +0.019 | −0.076 to +0.105 | – | 0.69 |
| Opening market, retrospective | 140 | +0.000 | −0.031 to +0.029 | −0.027 to +0.028 | 1.00 |
| Opening market, combined | 160 | +0.002 | −0.026 to +0.031 | −0.022 to +0.027 | 0.87 |
| Closing market, prospective | 20 | +0.024 | −0.078 to +0.114 | – | 0.63 |
| Closing market, retrospective | 140 | +0.000 | −0.031 to +0.030 | −0.029 to +0.033 | 0.99 |
| Closing market, combined | 160 | +0.003 | −0.026 to +0.032 | −0.024 to +0.033 | 0.83 |

**What the season can show.** Match-level differences against the closing market have a standard deviation of 0.19. With 230 prospective matches by the end of the season, the interval would extend about ±0.024 around the estimate. Over the full 380 matches it would be about ±0.019. The historical gap to Pinnacle closing prices was 0.033 per match, so a gap of that size would probably be detected, while one of 0.01 would not.

![Differences with 95% intervals](../outputs/evaluation/2026_27/figures/statistical_uncertainty.png)

![Cumulative difference between model and market](../outputs/evaluation/2026_27/figures/model_vs_market.png)

## Weekly results and recent trend

| Week ending | Matches | Prospective | Model | Historical rates | Model / market (matches) | Cumulative model | Cumulative market |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 27 December 2026 | 11 | 0 | 1.041 | 1.133 | 0.812 / 1.283 (1) | 1.034 | 1.031 |
| 20 December 2026 | 10 | 0 | 0.848 | 0.972 | 0.848 / 0.891 (10) | 1.035 | 1.029 |
| 13 December 2026 | 9 | 0 | 0.971 | 1.131 | 0.971 / 0.971 (9) | 1.048 | 1.038 |
| 6 December 2026 | 20 | 0 | 1.079 | 1.128 | 1.079 / 1.095 (20) | 1.053 | 1.043 |
| 29 November 2026 | 11 | 0 | 1.113 | 1.133 | 1.113 / 1.112 (11) | 1.048 | 1.034 |
| 22 November 2026 | 9 | 0 | 1.142 | 1.059 | 1.142 / 1.195 (9) | 1.042 | 1.026 |
| 8 November 2026 | 11 | 0 | 1.023 | 1.016 | 1.023 / 0.964 (11) | 1.033 | 1.011 |
| 1 November 2026 | 9 | 0 | 0.985 | 1.025 | 0.985 / 1.023 (9) | 1.034 | 1.017 |

Market columns use only matches with closing odds. Odds for the latest week are often added after the weekly update.

![Rolling 50-match log loss](../outputs/evaluation/2026_27/figures/rolling_performance.png)

## Calibration

A calibrated forecaster's 30% outcomes happen about 30% of the time.

![Calibration of the model and closing market](../outputs/evaluation/2026_27/figures/calibration.png)

## Where the model does better and worse

| Group | Matches | Prospective | Model | Historical rates | Difference from market | 95% interval |  |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Matchweeks 1-5 | 50 | 20 | 1.050 | 1.119 | −0.005 | −0.061 to +0.046 |  |
| Matchweeks 6 onwards | 120 | 0 | 1.030 | 1.078 | +0.007 | −0.028 to +0.041 |  |
| Promoted club involved | 48 | 5 | 0.957 | 1.039 | −0.036 | −0.105 to +0.029 | Small sample |
| No promoted club | 122 | 15 | 1.067 | 1.110 | +0.018 | −0.012 to +0.049 |  |
| Strong confidence | 35 | 3 | 0.888 | 1.030 | −0.024 | −0.086 to +0.039 | Small sample |
| Moderate confidence | 78 | 9 | 1.063 | 1.103 | −0.005 | −0.044 to +0.034 |  |
| Low confidence | 57 | 8 | 1.089 | 1.109 | +0.030 | −0.030 to +0.083 |  |

### Best and worst forecasts

| Forecast | Match | Evaluation | Model probability of the result | Closing market |
| --- | ---: | ---: | ---: | ---: |
| Best | Man City 3–2 Ipswich | Retrospective | 85.4% | 76.7% |
| Best | Arsenal 1–0 Hull | Retrospective | 82.1% | 82.9% |
| Best | Man City 1–0 Coventry | Retrospective | 78.5% | 79.5% |
| Worst | Nott'm Forest 3–1 Man City | Retrospective | 13.9% | 18.8% |
| Worst | Chelsea 0–2 Tottenham | Retrospective | 15.0% | 25.0% |
| Worst | Crystal Palace 1–1 Arsenal | Retrospective | 15.9% | – |

## Limitations

- Only 20 of the 170 evaluated forecasts are prospective. Most of the evidence is retrospective.
- 10 of the 170 matches do not yet have closing odds and are left out of market comparisons: fixture numbers 161, 162, 163, 164, 165, 166, 167, 168, 169, 170.
- Prospective forecasts use information available about a day before kick-off, retrospective ones information available 150 minutes before. Moving the retrospective cut-off back 24 hours changes log loss from 1.0403 to 1.0398, so the two are broadly comparable.
- Closing odds can reflect line-ups and other late information that the model does not have.
- The model has no direct information on injuries, transfers, managers, or cup and European fixtures.
- Early-season form inputs are filled with training medians: at least 30 of the 70 inputs in matchweeks 1–5, and 15 in matchweeks 6–10.
- The longer record favours the market. In walk-forward tests over the previous six seasons the same design trailed the average closing market by about 0.032 per match, so a near tie this season should be read in that light.
- In those tests, simpler benchmarks (Elo ratings alone, and Dixon-Coles) scored slightly better than the 70-feature model, and the model's strongest probabilities were somewhat too high.
- The historical walk-forward result of 0.985 may be slightly optimistic, because one of its five seasons was also used to choose regularisation strengths.
- Results are inspected weekly. The confirmatory test against the market is run once, at the end of the season.
- No betting returns are evaluated here, and nothing in this report demonstrates a profitable strategy.

## Method

The evaluation rules are set out in the [prospective evaluation](../docs/prospective_evaluation.md) document, and the checks for look-ahead bias are in the [validation summary](../docs/validation_summary.md). The method for the retrospective forecasts is in the [original protocol](../docs/evaluation_protocol_2026_27.md). All scored forecasts are in [`scored_fixtures.csv`](../outputs/evaluation/2026_27/scored_fixtures.csv).
