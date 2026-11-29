"""Static charts (matplotlib, PNG) for reports and the Excel export.

Every function takes an :class:`~commission_engine.engine.AnalysisResult`
(or its tables) and returns a matplotlib Figure; :func:`save_charts` writes
them all. A frontend will normally draw its own interactive charts from the
tables instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

if TYPE_CHECKING:
    from .engine import AnalysisResult

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
GRID = "#e4e3df"
SERIES_1 = "#2a78d6"  # current flat model
SERIES_2 = "#eb6834"  # tiered model
ZONE_COLORS = {"GREEN": "#0ca30c", "LIGHT_GREEN": "#1baf7a", "AMBER": "#fab219", "RED": "#d03b3b"}
DIVERGING = LinearSegmentedColormap.from_list("neg_pos", ["#d03b3b", "#f0efec", "#2a78d6"])

_money = FuncFormatter(lambda x, _: f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}")


def _style(ax: plt.Axes, title: str) -> None:
    ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", color=INK, fontsize=12, fontweight="bold", pad=12)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK_2, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _fig(w: float = 8, h: float = 4.5) -> tuple[Figure, plt.Axes]:
    fig, ax = plt.subplots(figsize=(w, h), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    return fig, ax


def cost_by_zone(result: "AnalysisResult") -> Figure:
    """Tiered commission on existing bookings by zone (bars labelled with $ and flight-days)."""
    z = result.tables["by_zone"]
    z = z[z["zone"] != "TOTAL"]
    fig, ax = _fig()
    colors = [ZONE_COLORS.get(n, SERIES_1) for n in z["zone"]]
    bars = ax.bar(z["zone"], z["commission_tiered"], color=colors, width=0.55, edgecolor=SURFACE, linewidth=2)
    for b, (_, r) in zip(bars, z.iterrows()):
        ax.annotate(f"${r.commission_tiered:,.0f}\n{int(r.flight_days)} flight-days @ {r.nominal_rate:.1%}",
                    (b.get_x() + b.get_width() / 2, b.get_height()), ha="center", va="bottom",
                    fontsize=8.5, color=INK_2, xytext=(0, 4), textcoords="offset points")
    ax.yaxis.set_major_formatter(_money)
    ax.margins(y=0.2)
    _style(ax, "Tiered commission cost by zone (existing bookings)")
    fig.tight_layout()
    return fig


def current_vs_new(result: "AnalysisResult") -> Figure:
    """Current flat vs tiered commission by zone and in total (grouped bars)."""
    z = result.tables["by_zone"]
    x = np.arange(len(z))
    w = 0.38
    fig, ax = _fig()
    ax.bar(x - w / 2 - 0.01, z["commission_flat3"], w, color=SERIES_1, label=f"Current flat {result.config.flat_rate:.0%}")
    ax.bar(x + w / 2 + 0.01, z["commission_tiered"], w, color=SERIES_2, label="Tiered")
    for i, r in z.iterrows():
        ax.annotate(f"{'+' if r.commission_delta >= 0 else '-'}${abs(r.commission_delta):,.0f}",
                    (i + w / 2, r.commission_tiered), ha="center", va="bottom", fontsize=8.5,
                    color=INK_2, xytext=(0, 3), textcoords="offset points")
    ax.set_xticks(x, z["zone"])
    ax.yaxis.set_major_formatter(_money)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK_2, loc="upper left")
    ax.margins(y=0.15)
    _style(ax, "Commission on existing bookings: current vs tiered")
    fig.tight_layout()
    return fig


def break_even_curve(result: "AnalysisResult") -> Figure:
    """Net impact vs number of incremental tickets, with break-even and current uplift marked."""
    c = result.tables["break_even_curve"]
    be = result.summary["break_even"]
    fig, ax = _fig()
    ax.axhline(0, color=INK_2, linewidth=1)
    ax.plot(c["inc_tickets"], c["net_impact"], color=SERIES_1, linewidth=2)
    n = be["a_net_impact_zero"].get("tickets")
    if n is not None:
        ax.axvline(n, color=GRID, linewidth=1, linestyle="--")
        ax.annotate(f"Break-even: {n:,.0f} incremental tickets", (n, 0), xytext=(6, 10),
                    textcoords="offset points", fontsize=8.5, color=INK)
    cur = be.get("current_inc_tickets") or 0
    if cur:
        y = float(np.interp(cur, c["inc_tickets"], c["net_impact"]))
        ax.plot([cur], [y], "o", color=SERIES_1, markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
        ax.annotate(f"Configured uplift: {cur:,.0f} tickets\nnet {'+' if y >= 0 else '-'}${abs(y):,.0f}",
                    (cur, y), xytext=(8, -26), textcoords="offset points", fontsize=8.5, color=INK_2)
    ax.yaxis.set_major_formatter(_money)
    ax.set_xlabel("Incremental commissionable tickets", color=INK_2, fontsize=9)
    _style(ax, "Net impact to the airline vs incremental tickets")
    fig.tight_layout()
    return fig


def sensitivity_heatmap(result: "AnalysisResult") -> Figure:
    """Net impact heatmap: uplift (rows) x cannibalisation (columns), diverging around $0."""
    p = result.tables["sensitivity_net_impact"]
    vals = p.values.astype(float)
    lim = max(abs(np.nanmin(vals)), abs(np.nanmax(vals)), 1.0)
    fig, ax = _fig(7, 4.5)
    im = ax.imshow(vals, cmap=DIVERGING, norm=TwoSlopeNorm(0, -lim, lim), aspect="auto")
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            v = vals[i, j]
            ax.text(j, i, f"{'-' if v < 0 else '+'}${abs(v):,.0f}", ha="center", va="center", fontsize=9,
                    color=INK if abs(v) < 0.6 * lim else SURFACE)
    ax.set_xticks(range(len(p.columns)), [f"{c:.0%}" for c in p.columns])
    ax.set_yticks(range(len(p.index)), [f"{u:.0%}" for u in p.index])
    ax.set_xlabel("Cannibalisation share", color=INK_2, fontsize=9)
    mode = result.config.sensitivity.uplift_mode
    ax.set_ylabel("GREEN uplift (other zones scaled)" if mode == "scale_profile" else "Uplift (all zones)",
                  color=INK_2, fontsize=9)
    _style(ax, "Net impact sensitivity")
    ax.grid(False)
    cb = fig.colorbar(im, ax=ax, format=_money, shrink=0.85)
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=INK_2, labelsize=8)
    fig.tight_layout()
    return fig


CHARTS = {
    "cost_by_zone": cost_by_zone,
    "current_vs_new": current_vs_new,
    "break_even_curve": break_even_curve,
    "sensitivity_heatmap": sensitivity_heatmap,
}


def save_charts(result: "AnalysisResult", out_dir: str | Path) -> dict[str, Path]:
    """Render every chart to ``out_dir`` as PNG. Returns {name: path}."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, fn in CHARTS.items():
        fig = fn(result)
        p = out / f"{name}.png"
        fig.savefig(p, facecolor=SURFACE)
        plt.close(fig)
        paths[name] = p
    return paths


def chart_png(result: "AnalysisResult", name: str) -> bytes:
    """Render one chart to PNG bytes (used by the API)."""
    from io import BytesIO

    fig = CHARTS[name](result)
    buf = BytesIO()
    fig.savefig(buf, format="png", facecolor=SURFACE)
    plt.close(fig)
    return buf.getvalue()
