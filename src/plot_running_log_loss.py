"""LinkedIn chart: running log loss for model, market and baseline, LIVE and REPLAY marked."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from season_engine import EVALUATION, ROOT

START = 10  # earlier running averages rest on too few matches to read
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = [("Baseline", "Historical rates", "#8a8a8a"), ("Market", "Market", "#f47230"), ("Model", "My model", "#257de0")]


def main(path=ROOT / "outputs" / "evaluation" / "2026_27" / "running_log_loss.png"):
    d = pd.read_csv(EVALUATION / "running_log_loss.csv")
    played = len(pd.read_csv(EVALUATION / "scored_fixtures.csv"))
    live, n = int((d.Label == "LIVE").sum()), len(d)
    assert (d.Label.iloc[:live] == "LIVE").all()
    d = d.assign(x=range(1, n + 1)).iloc[START - 1:]
    plt.rcParams["font.family"] = ["Inter", "DejaVu Sans"]
    fig = plt.figure(figsize=(10.8, 10.8), dpi=200, facecolor="white")
    ax = fig.add_axes([0.085, 0.185, 0.71, 0.635])
    ax.axvspan(0.5, live + 0.5, color="#257de0", alpha=0.08, lw=0)
    ax.axvline(live + 0.5, color=MUTED, lw=1, ls=(0, (4, 3)))
    for key, _, colour in SERIES:
        ax.plot(d.x, d[key], color=colour, lw=2.6, solid_capstyle="round", solid_joinstyle="round")
    ax.set_ylim(0.90, 1.20)
    assert d[["Model", "Market", "Baseline"]].stack().between(0.90, 1.20).all()
    ax.set_xlim(0.5, n + 0.5)
    top = ax.get_ylim()[1]
    ax.text(live / 2 + 0.5, top - 0.008, f"LIVE\n{live}", ha="center", va="top", color=INK, fontsize=15, fontweight="bold", linespacing=1.25)
    ax.text(live + 4, top - 0.008, f"REPLAY\n{n - live}, made on 28 December", ha="left", va="top", color=INK, fontsize=15, fontweight="bold", linespacing=1.25)
    ends = sorted(((d[k].iloc[-1], name, c) for k, name, c in SERIES))
    ys = [e[0] for e in ends]
    gap = 0.036
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    for y, (v, name, c) in zip(ys, ends):
        ax.plot([n + 1, n + 5], [v, y], color=c, lw=1.5, clip_on=False)
        ax.text(n + 6.5, y, f"{name}\n{v:.3f}", va="center", color=INK, fontsize=15, linespacing=1.2, clip_on=False)
    ax.grid(axis="y", color=GRID, lw=1)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(length=0, labelsize=14, colors=MUTED)
    ax.set_xticks([1, 20, 40, 60, 80, 100, 120, 140, 160])
    ax.set_xlabel("Matches scored, in kickoff order", fontsize=14, color=MUTED, labelpad=10)
    fig.text(0.05, 0.955, "The market is still ahead. Just.", fontsize=29, fontweight="bold", color=INK, va="top")
    fig.text(0.05, 0.9, "Running average log loss, Premier League 2026-27. Lower is better.", fontsize=17, color=MUTED, va="top")
    fig.text(0.05, 0.045, f"{n} of {played} matches: the {played - n} played on 26-27 December have no closing odds yet. Market is average closing\n"
             "odds with the margin removed. Lines start at match 10, as earlier averages are too jumpy to read.",
             fontsize=12.5, color=MUTED, va="bottom", linespacing=1.5)
    fig.savefig(path)
    plt.close(fig)


if __name__ == "__main__":
    main()
