"""Weekly update: refresh the records, score every played match, and rebuild the figures, report and notebook."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import evaluate_season
import forecast_log
import issue_forecasts
import leakage_tests
import retrospective_forecasts
import season_charts
import season_report
from season_data import CHECKS, refresh, uk_now
from season_engine import EVALUATION, ROOT

NOTEBOOK = ROOT / "notebooks" / "12_2026_27_season_evaluation.ipynb"


def run_notebook() -> None:
    import nbformat
    from nbclient import NotebookClient
    nb = nbformat.read(NOTEBOOK, as_version=4)
    NotebookClient(nb, timeout=300, kernel_name="python3", resources={"metadata": {"path": str(NOTEBOOK.parent)}}).execute()
    for cell in nb.cells:
        cell.metadata.pop("execution", None)
    nbformat.write(nb, NOTEBOOK)


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--no-refresh", action="store_true", help="use the saved records as they stand")
    a.add_argument("--unless-done-today", action="store_true", help="stop if today's report already exists")
    args = a.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    info = EVALUATION / "run_info.json"
    if args.unless_done_today and info.exists() and json.loads(info.read_text())["ReportDate"] == str(uk_now(now).date()):
        print("Today's report already exists")
        return
    forecast_log.verify()
    if not args.no_refresh:
        checks = refresh(now=now)
        CHECKS.write_text(json.dumps(checks, indent=2) + "\n")
        print(json.dumps(checks, indent=2))
        if checks["FixtureFeed"] == "OK":
            issue_forecasts.run(now, use_feed=False)
    retrospective_forecasts.main()
    leakage_tests.main()
    evaluate_season.main(now)
    season_charts.main()
    season_report.main()
    run_notebook()
    print(json.dumps(forecast_log.verify(), indent=2))


if __name__ == "__main__":
    main()
