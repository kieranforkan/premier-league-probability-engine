# Prospective evaluation, 2026–27

The model remains frozen, with all remaining fixtures evaluated prospectively throughout the 2026/27 season. Forecasts are recorded before kick-off, with performance assessed weekly against historical benchmarks and bookmaker closing probabilities.

## Rules

1. The reference model does not change this season. Its file hash is checked before every update.
2. Each match is forecast once, about 24 hours before kick-off. The first forecast recorded for a kick-off stands.
3. A match that is moved by more than 24 hours gets a new forecast for its new date. The earlier forecast stays on record and is not scored. A smaller change keeps the original forecast.
4. Whether a forecast is prospective is decided by the actual kick-off time: it must have been recorded before it.
5. Anything made at or after kick-off is a replay and is stored separately. Missed matches are listed as missed and counted as retrospective.
6. If a club's previous result is not yet known, its forecast waits for it, until three hours before kick-off.
7. New models get their own ID and are scored beside the reference model, not in place of it.

## Record

`prospective/records/` holds separate live, replay and experimental files. Each entry stores the probabilities, expected goals, the time it was made, the data cut-off, the model hash and the code version. Entries are linked by hashes, so later edits are detectable.

| Forecasts | Fixtures | Made |
|---|---|---|
| Original live | 1–20 | 9 and 28 August 2026 |
| Retrospective | 21–170 | 28 December 2026 |
| Recorded before kick-off | 171 onwards | From 28 December 2026 |

The ten forecasts for 29 and 30 December were recorded 32 to 56 hours ahead. Later matches are forecast about 24 hours ahead.

## Measures and benchmarks

- Log loss is the main measure, supported by the Brier score, accuracy and calibration.
- **Historical rates:** home, draw and away shares from 2015–16 to 2025–26.
- **Closing market:** average closing odds with the margin removed proportionally.
- **Opening market:** the average odds football-data.co.uk collects ahead of closing. These are early prices, not the first prices offered.
- The model is scored on the same matches as each market. Prospective, retrospective and combined figures are always separate.
- The share of the historical-to-market gap closed is reported with its interval, and only from 50 matches.

## Analysis plan

- **Main comparison:** mean model minus closing market log loss on prospective forecasts, with a 95% interval that resamples whole matchweeks (10,000 resamples, seed 42).
- **Also reported:** the other benchmarks, the Brier score, calibration, rolling results, and splits by stage of season, promoted clubs and confidence.
- **Timing:** one formal comparison after the final match on 30 May 2027. Weekly figures are interim. A significant weekly result is preliminary, not confirmatory.
- **Expected precision:** up to 230 more prospective forecasts, enough to detect a gap of about 0.035 with 80% power. An inconclusive result is likely.
- **Missing odds:** the final report goes ahead without any closing odds that are still unavailable, and lists the matches affected.
- The market is described as beaten only if the final interval lies wholly below zero.

## Changes to these rules

**28 December 2026**, before any match from fixture 171 had kicked off:

- Forecasts are made about 24 hours before kick-off. The earlier rule allowed up to 48.
- Rearranged matches get a new forecast. The earlier rule kept the first forecast whatever happened to the date.
- Opening-market prices were added as a second market benchmark.
