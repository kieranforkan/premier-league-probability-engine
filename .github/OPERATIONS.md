# Operations

| Run | When | What it does |
|---|---|---|
| Forecast | Hourly at 17 minutes past, December to June | Updates fixtures and results, and records any forecast due within 24.5 hours. Commits only when it records one. |
| Report | Mondays 09:00 UK time, second attempt 10:35 | All of the above, plus odds, scoring, figures, report, notebook and README. |

Both are in `.github/workflows/season.yml`. It is the only workflow that writes to the repository. `verify-records.yml` checks every push and reads the live feeds without writing.

Scheduled runs can start late. Hourly attempts mean one late or dropped run does not lose a forecast.

**Sources:** Fantasy Premier League for kick-offs and scores, football-data.co.uk for odds. If the fixture feed is down, forecasts wait until six hours before kick-off, then use the last saved records and say so in the record.

**Failures:** a failed run opens one issue assigned to the owner. Close it once resolved.

| Problem | Action |
|---|---|
| A source `FAILED` in `data_checks.json` | Usually clears by itself. The next report picks up the data. |
| Records or original files changed | Do not rerun. Restore the file from Git history. |
| Entry in `prospective/result_corrections.csv` | Check the official score. Recorded scores are never changed automatically. |
| A missed match | Nothing to repair. It is counted as retrospective. |

**By hand:** `python prospective/run.py forecast`, `report`, `check` or `status`. On GitHub: Actions, Season evaluation, Run workflow.

**To stop:** Actions, Season evaluation, "…", Disable workflow.
