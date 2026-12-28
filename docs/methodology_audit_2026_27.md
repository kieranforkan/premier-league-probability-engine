# Methodology and look-ahead audit

Findings from the August 2026 review and the December 2026 look-ahead audit, and how each is treated in the season evaluation. The frozen model was not changed in response to any of them.

| # | Finding | Effect | Treatment |
|---|---|---|---|
| 1 | Notebook 11 treated a result as known once the match had kicked off. A 19:30 result could have informed a 20:15 forecast. | 11 of the 150 retrospective fixtures would have broken a 150-minute rule. In six of them another match was still in progress. None of the 20 original live forecasts was affected. | Results now count only 150 minutes after kick-off. |
| 2 | The August schedule held default kick-off times for many matches. | 86 of the first 170 matches kicked off at a different time, 54 of them on a different date. | Actual kick-off times are used, and the original schedule is kept unchanged. |
| 3 | The regularisation strengths were chosen on 2023–24, which is also one of the five walk-forward test seasons. | The historical walk-forward log loss of 0.9850 may be slightly optimistic. | Disclosed. No 2026–27 match was used for selection, so this season's figures are unaffected. |
| 4 | Missing form values are filled with training medians. | At least 30 of 70 inputs were filled in matchweeks 1–5, and 15 in matchweeks 6–10. This pulls early forecasts towards an average club. | Disclosed. Matchweeks 1–5 are reported separately. |
| 5 | The unregularised home-goals model uses 55 of the 70 columns, because the full matrix is linearly dependent. | None on predictions. | Documented in the README. |
| 6 | Closing odds can include information released after the model's data cut-off. | The comparison favours the market. | Disclosed. Early prices are reported as a second benchmark. |
| 7 | Only 20 forecasts were issued live before 28 December 2026. | Fixtures 21–170 cannot be presented as predictions. | Labelled retrospective throughout and reported separately. |
| 8 | Prospective forecasts use a cut-off about 24 hours before kick-off, retrospective ones 150 minutes. | Prospective forecasts can miss results from the previous evening, mostly in league positions. | Measured by the horizon check in the evaluation protocol. |
| 9 | Closing odds for fixtures 1–160 were first read from a web page, and 13 of 160 needed a third reading to settle a conflict. | Possible transcription error in the first market figures. | Replaced by the source file when it is next downloaded. Any revised price is listed in `data_checks.json`. |

## Evidence

- `src/leakage_tests.py` rebuilds the August forecasts exactly, and finds no leakage in 150 fixtures at either cut-off. Results are in `outputs/evaluation/2026_27/leakage_test_report.json`.
- `src/verify_production_bundle.py` confirms the model file matches its recorded hash and reproduces its 20 reference predictions.
- `src/forecast_log.py` checks that no recorded forecast or protected file has changed.

## A note on dates

The retrospective method was settled before scoring, but both were first published together on or after 28 December 2026. The public history therefore cannot confirm that order independently. The prospective forecasts do not depend on it, as each is published before kick-off.
