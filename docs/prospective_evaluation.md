# Prospective evaluation, 2026-27

## Rules

1. The reference model does not change this season. Its file hash is checked before every run.
2. The first forecast recorded for a fixture stands.
3. Anything made at or after kick-off is a replay and is stored separately.
4. Missed fixtures are listed as missed and never filled in later as live.
5. New models get their own ID and are scored beside the reference model, not in place of it.

## Record

`prospective/records/` holds separate live, replay and experimental files. Each live entry stores the probabilities, the time it was made, the data cut-off, the model hash, the code version and all 70 features. Entries are linked by hashes, so later edits are detectable.

A scheduled job updates results, records forecasts within 48 hours of kick-off, stores odds with the time they were read, and rebuilds the scorecard.

```text
python prospective/run.py verify    check the record has not been altered
python prospective/run.py status    list any missed fixtures
```

## Analysis plan

- **Main comparison:** mean model minus market log loss on live forecasts, using average closing odds with the margin removed proportionally, and a 95% interval that resamples matchweeks.
- **Also reported:** the baseline, Brier score and calibration.
- **Timing:** one formal comparison after the final match on 30 May 2027. Weekly figures are interim and are not tested.
- **Expected precision:** up to 230 live forecasts, enough to detect a gap of about 0.035 with 80% power. An inconclusive result is likely.
