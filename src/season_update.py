"""Rebuild the season evaluation: leakage tests, scores, figures, report and notebook."""
from __future__ import annotations

from datetime import datetime, timezone

import leakage_tests
import season_charts
import season_evaluation
import season_report
from season_engine import ROOT

NOTEBOOK = ROOT / "notebooks" / "12_2026_27_season_evaluation.ipynb"


def run_notebook() -> None:
    import nbformat
    from nbclient import NotebookClient
    nb = nbformat.read(NOTEBOOK, as_version=4)
    NotebookClient(nb, timeout=300, kernel_name="python3", resources={"metadata": {"path": str(NOTEBOOK.parent)}}).execute()
    for cell in nb.cells:
        cell.metadata.pop("execution", None)
    nbformat.write(nb, NOTEBOOK)


def main(now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    leakage_tests.main()
    season_evaluation.main(now)
    season_charts.main()
    season_report.main()
    run_notebook()


if __name__ == "__main__":
    main()
