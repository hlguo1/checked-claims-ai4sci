#!/usr/bin/env python3
"""Generate publication-grade Figure 1 (Wilson interval forest plot) from data/summary_results.json."""

import json
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY_PATH = os.path.join(BASE, "data", "summary_results.json")
OUT_PDF = os.path.join(BASE, "paper", "figure1.pdf")


def main():
    res = json.load(open(SUMMARY_PATH))
    rows = res["figure1_rows"]
    # rows: list of {"label", "high": {"pct", "lo_pct", "hi_pct"}, "low": {"pct", "lo_pct", "hi_pct"}}

    plt.rcParams.update({
        "font.family": "serif",
        "font.size": 9,
        "axes.labelsize": 9,
        "axes.titlesize": 9.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 9,
        "legend.fontsize": 8.2,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })

    fig, ax = plt.subplots(figsize=(5.8, 2.55))
    n = len(rows)
    y_positions = list(range(n - 1, -1, -1))
    offset = 0.14

    for idx, row in enumerate(rows):
        y = y_positions[idx]
        hi = row["high"]
        lo = row["low"]
        # High: filled dark slate/blue-gray circle
        ax.plot(
            [hi["lo_pct"], hi["hi_pct"]], [y + offset, y + offset],
            color="#203040", linewidth=1.25, solid_capstyle="round", zorder=2,
        )
        ax.scatter(
            [hi["pct"]], [y + offset],
            s=28, color="#203040", edgecolor="#203040", linewidth=0.9, zorder=3,
            label="high: candidates tested by measurement" if idx == 0 else None,
        )
        # Low: open white circle with dark border
        ax.plot(
            [lo["lo_pct"], lo["hi_pct"]], [y - offset, y - offset],
            color="#556677", linewidth=1.1, solid_capstyle="round", zorder=2,
        )
        ax.scatter(
            [lo["pct"]], [y - offset],
            s=28, facecolor="white", edgecolor="#203040", linewidth=1.0, zorder=3,
            label="low: predict-only" if idx == 0 else None,
        )

    ax.set_yticks(y_positions)
    ax.set_yticklabels([r["label"] for r in rows])
    ax.set_xlabel("studies with an adverse record (%), 95% Wilson interval")
    max_x = max(max(r["high"]["hi_pct"], r["low"]["hi_pct"]) for r in rows)
    ax.set_xlim(-1.5, max(62, max_x + 4))
    ax.set_ylim(-0.55, n - 0.45)
    ax.xaxis.grid(True, linestyle="-", linewidth=0.4, color="#e3e6ea", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#88929b")
    ax.spines["bottom"].set_color("#88929b")
    ax.tick_params(axis="y", length=0, pad=6)
    ax.tick_params(axis="x", color="#88929b")

    ax.legend(
        loc="center right",
        bbox_to_anchor=(0.99, 0.28),
        frameon=True,
        facecolor="white",
        edgecolor="#d0d7de",
        handletextpad=0.5,
        borderpad=0.45,
    )

    fig.tight_layout(pad=0.6)
    os.makedirs(os.path.dirname(OUT_PDF), exist_ok=True)
    fig.savefig(OUT_PDF, bbox_inches="tight")
    plt.close(fig)
    print(f"Wrote {OUT_PDF}")


if __name__ == "__main__":
    main()
