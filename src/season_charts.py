"""Season evaluation figures. One visual identity: model purple, market green, historical rates grey."""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager

from season_engine import EVALUATION, ROOT

FIGURES = EVALUATION / "figures"
MODEL, MARKET, HISTORICAL = "#7b2d8e", "#00935a", "#8a8590"
INK, MUTED, GRID, TINT = "#19131d", "#6b6470", "#e9e4ea", "#f3ecf5"
START = 10   # earlier cumulative averages rest on too few matches to read

for f in (ROOT / "assets" / "fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(str(f))
plt.rcParams.update({"font.family": ["Geist"], "font.size": 13, "text.color": INK, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": "#c9c2cc", "axes.linewidth": 1,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
                     "xtick.major.size": 0, "ytick.major.size": 0, "axes.axisbelow": True, "savefig.facecolor": "white"})


def canvas(title, subtitle, note, box=(0.075, 0.215, 0.77, 0.575), size=(11, 8.25)):
    fig = plt.figure(figsize=size, dpi=150, facecolor="white")
    fig.text(0.05, 1 - 0.45 / size[1], title, fontsize=25, fontweight="semibold", va="top")
    fig.text(0.05, 1 - 1.03 / size[1], subtitle, fontsize=15, color=MUTED, va="top", linespacing=1.4)
    fig.text(0.05, 0.035, note, fontsize=11, color=MUTED, va="bottom", linespacing=1.5)
    return fig, fig.add_axes(box) if box else None


def save(fig, name):
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / f"{name}.png", metadata={"Software": None})
    plt.close(fig)


def end_labels(ax, x, items, gap):
    """Direct labels at the line ends, spread so they never overlap."""
    items = sorted(items)
    y = [v for v, *_ in items]
    for i in range(1, len(y)):
        y[i] = max(y[i], y[i - 1] + gap)
    y = np.array(y) - (np.mean(y) - np.mean([v for v, *_ in items]))
    span = ax.get_xlim()[1] - ax.get_xlim()[0]
    for yy, (v, name, colour) in zip(y, items):
        ax.plot([x + span * .008, x + span * .03], [v, yy], color=colour, lw=1.4, clip_on=False)
        ax.text(x + span * .038, yy, f"{name}\n{v:.3f}", va="center", fontsize=13, linespacing=1.15, clip_on=False)


def shade_prospective(ax, d):
    """Mark every run of prospective forecasts."""
    flag = (d.Evaluation == "Prospective").to_numpy()
    edges = np.flatnonzero(np.diff(np.r_[0, flag.astype(int), 0]))
    for a, b in edges.reshape(-1, 2):
        ax.axvspan(a + 0.5, b + 0.5, color=TINT, lw=0, zorder=0)


def lines(ax, d, prefix):
    for key, colour in (("Historical", HISTORICAL), ("Closing", MARKET), ("Model", MODEL)):
        ax.plot(d.Match, d[prefix + key], color=colour, lw=2.3, solid_capstyle="round", solid_joinstyle="round")
    ax.grid(axis="y", color=GRID)


def split_note(d, first=1):
    p, seen = int((d.Evaluation == "Prospective").sum()), (d.Evaluation[d.Match >= first] == "Prospective").any()
    if not seen:
        return f"{p} of the {len(d)} forecasts are prospective, all among the first matches; {len(d) - p} are retrospective walk-forward forecasts."
    return f"Shaded: {p} prospective forecasts, issued before kick-off. Unshaded: {len(d) - p} retrospective walk-forward forecasts."


def cumulative(run, total):
    d = run[run.Match >= START]
    fig, ax = canvas("Cumulative log loss", "Premier League 2026–27. Lower is better.",
                     f"{split_note(run)}\n{len(run)} of {total} matches played have closing odds. Lines start at match {START}. "
                     "Market: average closing odds, margin removed.")
    ax.set_xlim(0.5, len(run) + 0.5)
    shade_prospective(ax, run)
    lines(ax, d, "Cumulative")
    v = d[["CumulativeModel", "CumulativeClosing", "CumulativeHistorical"]]
    ax.set_ylim(np.floor(v.min().min() * 20 - .4) / 20, np.ceil(v.max().max() * 20 + .4) / 20)
    ax.set_xlabel("Matches with closing odds, in kick-off order", labelpad=10)
    r = run.iloc[-1]
    end_labels(ax, len(run), [(r.CumulativeModel, "Model", MODEL), (r.CumulativeClosing, "Closing market", MARKET),
                              (r.CumulativeHistorical, "Historical rates", HISTORICAL)], 0.12 * np.ptp(ax.get_ylim()))
    save(fig, "cumulative_log_loss")


def rolling(run, window):
    d = run[run.RollingModel.notna()]
    if d.empty:
        return
    fig, ax = canvas(f"Rolling {window}-match log loss", "Premier League 2026–27. Lower is better.",
                     f"{split_note(run, window)}\nEach point averages the latest {window} matches with closing odds.")
    ax.set_xlim(window - 0.5, len(run) + 0.5)
    shade_prospective(ax, run)
    lines(ax, d, "Rolling")
    ax.set_xlabel("Matches with closing odds, in kick-off order", labelpad=10)
    r = run.iloc[-1]
    end_labels(ax, len(run), [(r.RollingModel, "Model", MODEL), (r.RollingClosing, "Closing market", MARKET),
                              (r.RollingHistorical, "Historical rates", HISTORICAL)], 0.12 * np.ptp(ax.get_ylim()))
    save(fig, "rolling_performance")


def gap(run):
    d = run[run.Match >= 20]
    fig, ax = canvas("Model against the closing market", "Cumulative difference in log loss, model minus market, with 95% interval.",
                     f"{split_note(run)}\nPointwise intervals, not adjusted for repeated inspection. Starts at match 20.", box=(0.085, 0.215, 0.79, 0.575))
    ax.set_xlim(0.5, len(run) + 0.5)
    shade_prospective(ax, run)
    ax.fill_between(d.Match, d.GapLow, d.GapHigh, color=MODEL, alpha=0.16, lw=0)
    ax.axhline(0, color=MARKET, lw=2)
    ax.plot(d.Match, d.CumulativeGap, color=MODEL, lw=2.3)
    limit = 1.12 * np.abs(d[["GapLow", "GapHigh"]].to_numpy()).max()
    ax.set_ylim(-limit, limit)
    ax.grid(axis="y", color=GRID)
    ax.set_xlabel("Matches with closing odds, in kick-off order", labelpad=10)
    x = 0.985
    ax.text(x, 0.965, "Market more accurate ", transform=ax.transAxes, ha="right", va="top", fontsize=13, color=MUTED)
    ax.text(x, 0.035, "Model more accurate ", transform=ax.transAxes, ha="right", va="bottom", fontsize=13, color=MUTED)
    v = run.CumulativeGap.iloc[-1]
    ax.text(len(run) * 1.012, v, f"{v:+.3f}".replace("-", "−"), va="center", fontsize=14, fontweight="semibold", clip_on=False)
    save(fig, "model_vs_market")


def calibration(bins, n):
    fig, _ = canvas("Probability calibration", "Forecast probability against observed frequency, all evaluated matches.",
                    "Home, draw and away probabilities pooled in ten bins, with 95% Wilson intervals. Larger points hold more forecasts.\n"
                    "Points on the diagonal are perfectly calibrated. Bins with fewer than five forecasts are omitted.", box=None)
    for i, (key, name, colour) in enumerate((("Model", "Model", MODEL), ("Closing", "Closing market", MARKET))):
        ax = fig.add_axes([0.08 + 0.46 * i, 0.19, 0.40, 0.55])
        d = bins[(bins.Set == "Combined") & (bins.Forecaster == key) & (bins.Count >= 5)]
        ax.plot([0, 1], [0, 1], color="#b9b2bd", lw=1.4, ls=(0, (4, 3)))
        ax.vlines(d.MeanForecast, d.Low, d.High, color=colour, lw=2, alpha=0.45)
        ax.scatter(d.MeanForecast, d.ObservedRate, s=40 + 1.3 * d.Count, color=colour, edgecolor="white", lw=1.5, zorder=3)
        ax.set(xlim=(0, 1), ylim=(0, 1), xticks=np.arange(0, 1.01, .25), yticks=np.arange(0, 1.01, .25))
        ax.set_xticklabels([f"{t:.0%}" for t in ax.get_xticks()]); ax.set_yticklabels([f"{t:.0%}" for t in ax.get_yticks()])
        ax.grid(color=GRID)
        ax.set_title(f"{name}, {int(d.Count.sum() + bins[(bins.Set == 'Combined') & (bins.Forecaster == key) & (bins.Count < 5)].Count.sum()) // 3} matches",
                     loc="left", fontsize=15, fontweight="medium", pad=12)
        ax.set_xlabel("Forecast probability", labelpad=8)
        if i == 0:
            ax.set_ylabel("Observed frequency", labelpad=8)
    save(fig, "calibration")


def uncertainty(summary):
    fig, _ = canvas("How certain are the differences?", "Mean difference in log loss, model minus benchmark, with 95% bootstrap intervals.",
                    "Intervals resample whole matchweeks where at least five are available, otherwise single matches (marked *).\n"
                    "An interval that crosses zero does not separate the model from the benchmark.", box=None)
    sets = summary.set_index("Set")
    names = ["Prospective", "Retrospective", "Combined"]
    values = [abs(sets.loc[s].get(f"Gap_{b}{k}", 0) or 0) for s in names for b in ("Historical", "Closing")
              for k in ("_Low", "_High", "_WeekLow", "_WeekHigh")]
    limit = 1.1 * np.nanmax(values)
    for i, (b, title, colour) in enumerate((("Historical", "Against historical rates", HISTORICAL), ("Closing", "Against the closing market", MARKET))):
        ax = fig.add_axes([0.19 + 0.405 * i, 0.21, 0.36, 0.51])
        ax.axvline(0, color=colour, lw=2)
        for y, s in enumerate(reversed(names)):
            r = sets.loc[s]
            week = pd.notna(r.get(f"Gap_{b}_WeekLow"))
            lo, hi = (r[f"Gap_{b}_WeekLow"], r[f"Gap_{b}_WeekHigh"]) if week else (r.get(f"Gap_{b}_Low"), r.get(f"Gap_{b}_High"))
            ax.plot([lo, hi], [y, y], color=MODEL, lw=3, alpha=0.45, solid_capstyle="round")
            ax.scatter(r[f"Gap_{b}"], y, s=95, color=MODEL, edgecolor="white", lw=1.5, zorder=3)
            ax.text(r[f"Gap_{b}"], y + 0.17, f"{r[f'Gap_{b}']:+.3f}{'' if week else '*'}".replace("-", "−"), ha="center", fontsize=13,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5}, zorder=4)
            if i == 0:
                ax.text(-0.06, y, s, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=14, color=INK)
            ax.text(-limit * 0.98, y - 0.24, f"{int(r[f'Matches_{b}'])} matches", fontsize=11, color=MUTED, va="center")
        ax.set(xlim=(-limit, limit), ylim=(-0.5, 2.5), yticks=[])
        ax.grid(axis="x", color=GRID)
        ax.set_title(title, loc="left", fontsize=15, fontweight="medium", pad=12)
        ax.set_xlabel("Model better  |  Benchmark better", labelpad=9)
    save(fig, "statistical_uncertainty")


def breakdown(summary):
    fig, _ = canvas("Prospective and retrospective performance", "Mean log loss on matches with closing odds. Lower is better.",
                    "Prospective: issued before kick-off. Retrospective: generated afterwards from information available before each match.\n"
                    "The two are never merged without being labelled as combined.", box=None)
    sets = summary.set_index("Set")
    ax = fig.add_axes([0.19, 0.20, 0.755, 0.53])
    for y, s in enumerate(["Combined", "Retrospective", "Prospective"]):
        r = sets.loc[s]
        pts = [(r.LL_HistoricalOnClosing, HISTORICAL), (r.LL_Closing, MARKET), (r.LL_ModelOnClosing, MODEL)]
        ax.plot([min(p for p, _ in pts), max(p for p, _ in pts)], [y, y], color="#d9d2dc", lw=3, zorder=1)
        for (v, c), shape in zip(pts, ("D", "s", "o")):
            ax.scatter(v, y, s=150, color=c, marker=shape, edgecolor="white", lw=1.6, zorder=3)
        close = abs(r.LL_Closing - r.LL_ModelOnClosing) < 0.012
        ax.text(r.LL_ModelOnClosing, y + 0.18, f"{r.LL_ModelOnClosing:.3f}", ha="center", fontsize=13)
        ax.text(r.LL_Closing, y - (0.27 if close else -0.18), f"{r.LL_Closing:.3f}", ha="center", fontsize=13)
        ax.text(r.LL_HistoricalOnClosing, y + 0.18, f"{r.LL_HistoricalOnClosing:.3f}", ha="center", fontsize=13)
        ax.text(-0.02, y, f"{s}\n", transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=14, linespacing=1.0)
        ax.text(-0.02, y - 0.1, f"{int(r.Matches_Closing)} matches", transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=11.5, color=MUTED)
    ax.set(ylim=(-0.55, 2.55), yticks=[])
    ax.margins(x=0.08)
    ax.grid(axis="x", color=GRID)
    handles = [ax.scatter([], [], s=110, color=c, marker=m, label=l) for l, c, m in
               (("Model", MODEL, "o"), ("Closing market", MARKET, "s"), ("Historical rates", HISTORICAL, "D"))]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.042, 0.83), ncol=3, frameon=False, fontsize=13, handletextpad=0.2, columnspacing=1.6)
    ax.set_xlabel("Log loss", labelpad=8)
    save(fig, "live_vs_retrospective")


def progress(info, summary):
    n = summary.set_index("Set").Matches
    p, r, total = int(n.Prospective), int(n.Retrospective), info["MatchesInSeason"]
    fig, ax = canvas("Season progress", f"{p + r} of {total} matches evaluated ({(p + r) / total:.0%}).",
                     "Prospective forecasts were issued before kick-off. Retrospective ones were generated afterwards. The model is frozen throughout.",
                     box=(0.05, 0.44, 0.90, 0.22), size=(11, 5.4))
    left = 0
    for i, (v, c, label) in enumerate(((p, MODEL, "Prospective"), (r, "#c39fcd", "Retrospective"), (total - p - r, "#ddd6e0", "Remaining"))):
        ax.barh(0, max(v - 1.2, 0), left=left, color=c, height=1)
        left += v
        fig.patches.append(plt.Rectangle((0.05 + 0.22 * i, 0.332), 0.012, 0.0245, color=c, transform=fig.transFigure))
        fig.text(0.07 + 0.22 * i, 0.344, label, fontsize=14, va="center", color=MUTED)
        fig.text(0.07 + 0.22 * i, 0.262, str(v), fontsize=22, va="center", fontweight="semibold")
    ax.set(xlim=(0, total), ylim=(-0.5, 0.5))
    ax.axis("off")
    save(fig, "season_progress")


def main():
    info = json.loads((EVALUATION / "run_info.json").read_text())
    summary, run = pd.read_csv(EVALUATION / "summary.csv"), pd.read_csv(EVALUATION / "running_performance.csv")
    cumulative(run, info["MatchesPlayed"])
    rolling(run, 50)
    gap(run)
    calibration(pd.read_csv(EVALUATION / "calibration.csv"), info["MatchesPlayed"])
    uncertainty(summary)
    breakdown(summary)
    progress(info, summary)


if __name__ == "__main__":
    main()
