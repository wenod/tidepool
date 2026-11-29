"""The dashboard: one HTML page for a station's month of tides."""
from __future__ import annotations

from datetime import date, datetime
from html import escape

from .tides import Tide, daily_range, next_tide, on_day, tide_curve, tidepool_windows

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
:root {{ --accent: #1d5fa8; }}
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 52rem; padding: 0 1rem; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ padding: .25rem .5rem; border-bottom: 1px solid #ddd; text-align: left; }}
.low {{ color: var(--accent); }}
figure.day {{ margin: .5rem 0; }}
figure.day figcaption {{ font-size: .85rem; color: #555; }}
figure.day svg {{ display: block; max-width: 100%; height: auto; }}
</style></head><body>
<h1>{title}</h1>
<p>Next high: {next_high}. Next low: {next_low}.</p>
<h2>Tidepool windows</h2>
<ul>{windows}</ul>
<h2>Daily tides</h2>
{days}
<h2>Tides</h2>
<table><tr><th>When</th><th>Height (ft)</th><th></th><th>Day's range</th></tr>{rows}</table>
</body></html>
"""


WIDTH = 360  # px for the whole day: 1440 minutes, 4 minutes a pixel
HEIGHT = 90
PAD = 14  # px above the highest and below the lowest tide, room for the low-tide labels


def _x(when: datetime, day: date) -> float:
    return (when - datetime.combine(day, datetime.min.time())).total_seconds() / 60 * WIDTH / 1440


def _y(height_ft: float, lo: float, hi: float) -> float:
    """Height in feet to y in the day's box: `hi` at PAD from the top, `lo` at PAD from the bottom."""
    if hi == lo:
        return HEIGHT / 2
    return PAD + (hi - height_ft) / (hi - lo) * (HEIGHT - 2 * PAD)


def _feet(y: float, lo: float, hi: float) -> float:
    """The inverse of `_y`."""
    if hi == lo:
        return lo
    return hi - (y - PAD) / (HEIGHT - 2 * PAD) * (hi - lo)


def _day_svg(day: date, day_tides: list[Tide], lo: float, hi: float) -> str:
    """The day's tides as a curve, with a dot and its height at each low."""
    points = " ".join(f"{_x(when, day):.1f},{_y(h, lo, hi):.1f}" for when, h in tide_curve(day_tides))
    marks = []
    for t in day_tides:
        if not t.is_low:
            continue
        cx, cy = _x(t.when, day), _y(t.height_ft, lo, hi)
        marks.append(
            f'<circle class="low-mark" cx="{cx:.1f}" cy="{cy:.1f}" r="3" fill="var(--accent)"/>'
            f'<text class="low-label" x="{min(max(cx, 20), WIDTH - 20):.1f}" y="{cy + 12:.1f}" '
            f'font-size="10" text-anchor="middle" fill="var(--accent)">{t.height_ft:.1f} ft</text>'
        )
    return (
        f'<svg width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-label="Tides on {day:%a %d %b}">'
        f'<polyline class="curve" fill="none" stroke="var(--accent)" stroke-width="2" points="{points}"/>'
        f'{"".join(marks)}</svg>'
    )


def _days(tides: list[Tide]) -> str:
    """One figure per day, in date order, each with its day's curve."""
    figures = []
    for day in sorted({t.when.date() for t in tides}):
        todays = on_day(tides, day)
        heights = [t.height_ft for t in todays]
        figures.append(
            f'<figure class="day"><figcaption>{day:%a %d %b}</figcaption>'
            f"{_day_svg(day, todays, min(heights), max(heights))}</figure>"
        )
    return "\n".join(figures)


def _when(tide: Tide | None) -> str:
    return tide.when.strftime("%a %d %b %H:%M") + f" ({tide.height_ft:.1f} ft)" if tide else "none"


def _first_of_day(tides: list[Tide]) -> list[bool]:
    """True for each tide that is the first row of its day in the table."""
    return [i == 0 or t.when.date() != tides[i - 1].when.date() for i, t in enumerate(tides)]


def dashboard(station: str, tides: list[Tide], now: datetime, below_ft: float = 0.0) -> str:
    rows = "".join(
        f'<tr class="{"low" if t.is_low else "high"}"><td>{t.when:%a %d %b %H:%M}</td>'
        f"<td>{t.height_ft:.2f}</td><td>{'Low' if t.is_low else 'High'}</td>"
        f"<td>{(daily_range(tides, t.when.date()) or '') if first else ''}</td></tr>"
        for t, first in zip(tides, _first_of_day(tides))
    )
    windows = "".join(
        f"<li>{w.start:%a %d %b %H:%M}–{w.end:%H:%M}, low {w.low.height_ft:.1f} ft</li>" for w in tidepool_windows(tides, below_ft)
    ) or (
        "<li>No minus tides this month.</li>" if below_ft == 0 else f"<li>No low tides at or below {below_ft:g} ft this month.</li>"
    )
    return PAGE.format(
        title=escape(f"Tides at {station}"),
        next_high=escape(_when(next_tide(tides, now, "H"))),
        next_low=escape(_when(next_tide(tides, now, "L"))),
        windows=windows,
        days=_days(tides),
        rows=rows,
    )
