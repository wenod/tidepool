import io
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path

from tidepool.cli import main
from tidepool.render import dashboard
from tidepool.tides import daily_range, load, next_tide, on_day, parse_predictions, tide_curve, tidepool_windows

FIXTURES = Path(__file__).parent / "fixtures"


class TidesTest(unittest.TestCase):
    def setUp(self):
        self.sf = load(FIXTURES / "hilo-9414290.json")

    def test_parses_a_month_of_highs_and_lows_in_order(self):
        self.assertEqual(len(self.sf), 120)
        self.assertEqual(self.sf, sorted(self.sf, key=lambda t: t.when))
        self.assertEqual({t.kind for t in self.sf}, {"H", "L"})

    def test_next_tide(self):
        first = next_tide(self.sf, datetime(2026, 12, 1))
        self.assertEqual((first.when, first.kind), (datetime(2026, 12, 1, 5, 45), "H"))
        low = next_tide(self.sf, datetime(2026, 12, 1), "L")
        self.assertEqual(low.kind, "L")
        self.assertIsNone(next_tide(self.sf, datetime(2027, 1, 1)))

    def test_daily_range(self):
        r = daily_range(self.sf, date(2026, 12, 1))
        self.assertGreater(r, 0)
        self.assertIsNone(daily_range(self.sf, date(2027, 1, 1)))

    def test_tidepool_windows_are_minus_tides(self):
        windows = tidepool_windows(self.sf)
        self.assertTrue(all(w.low.height_ft <= 0 for w in windows))
        self.assertTrue(all(w.start < w.low.when < w.end for w in windows))

    def test_empty_response(self):
        self.assertEqual(parse_predictions({}), [])

    def test_dashboard_names_the_station(self):
        page = dashboard("San Francisco", self.sf, datetime(2026, 12, 1))
        self.assertIn("Tides at San Francisco", page)
        self.assertIn("Next high: Tue 01 Dec 05:45", page)

    def test_dashboard_uses_the_below_threshold(self):
        default = dashboard("San Francisco", self.sf, datetime(2026, 12, 1))
        higher = dashboard("San Francisco", self.sf, datetime(2026, 12, 1), below_ft=0.5)
        self.assertGreater(higher.count("<li>"), default.count("<li>"))
        self.assertEqual(higher.count("<li>"), len(tidepool_windows(self.sf, 0.5)))

    def test_dashboard_shows_each_days_range_once(self):
        page = dashboard("San Francisco", self.sf, datetime(2026, 12, 1))
        rows = re.findall(r'<tr class="(?:low|high)">(.*?)</tr>', page)
        self.assertEqual(len(rows), len(self.sf))
        ranges = [re.findall(r"<td>(.*?)</td>", row)[-1] for row in rows]
        days = {t.when.date() for t in self.sf}
        self.assertEqual(len(days), 31)
        self.assertEqual(sum(1 for r in ranges if r), 31)
        for t, r in zip(self.sf, ranges):
            if r:
                self.assertEqual(r, str(daily_range(self.sf, t.when.date())))


class TideCurveTest(unittest.TestCase):
    def test_curve_stays_within_the_day_and_hits_each_end(self):
        for name in ("hilo-9414290.json", "hilo-8518750.json", "hilo-9447130.json"):
            tides = load(FIXTURES / name)
            for day in sorted({t.when.date() for t in tides}):
                todays = on_day(tides, day)
                with self.subTest(fixture=name, day=day):
                    points = tide_curve(todays)
                    heights = [t.height_ft for t in todays]
                    lo, hi = min(heights), max(heights)
                    for when, height in points:
                        self.assertGreaterEqual(height, lo - 1e-9)
                        self.assertLessEqual(height, hi + 1e-9)
                        self.assertEqual(when.date(), day)
                    self.assertEqual(points[0], (todays[0].when, todays[0].height_ft))
                    self.assertEqual(points[-1], (todays[-1].when, todays[-1].height_ft))
                    for (a, _), (b, _) in zip(points, points[1:]):
                        self.assertLess(a, b)

    def test_one_tide_is_just_its_point(self):
        tide = load(FIXTURES / "hilo-9414290.json")[0]
        self.assertEqual(tide_curve([tide]), [(tide.when, tide.height_ft)])

    def test_no_tides_is_empty(self):
        self.assertEqual(tide_curve([]), [])


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([str(FIXTURES / "hilo-9414290.json"), "--now", "2026-12-01T00:00", *args]), 0)
        return out.getvalue()

    def windows(self, output):
        line = next(l for l in output.splitlines() if l.startswith("Tidepool windows"))
        return int(line.rsplit(":", 1)[1])

    def test_below_finds_more_windows_than_the_default(self):
        self.assertGreater(self.windows(self.run_cli("--below", "0.5")), self.windows(self.run_cli()))

    def test_below_defaults_to_minus_tides(self):
        sf = load(FIXTURES / "hilo-9414290.json")
        self.assertEqual(self.windows(self.run_cli()), len(tidepool_windows(sf)))

    def test_below_is_passed_to_the_dashboard(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "sf.html"
            self.run_cli("--below", "0.5", "--html", str(out))
            sf = load(FIXTURES / "hilo-9414290.json")
            self.assertEqual(out.read_text().count("<li>"), len(tidepool_windows(sf, 0.5)))


class DailyCurveTest(unittest.TestCase):
    FIGURE = re.compile(r'<figure class="day"><figcaption>(.*?)</figcaption>(<svg.*?</svg>)</figure>', re.S)

    def each_day(self):
        for name in ("hilo-9414290.json", "hilo-8518750.json", "hilo-9447130.json"):
            tides = load(FIXTURES / name)
            page = dashboard(name, tides, datetime(2026, 12, 1))
            days = sorted({t.when.date() for t in tides})
            figures = self.FIGURE.findall(page)
            yield name, tides, page, days, figures

    def test_one_svg_per_day_in_date_order(self):
        for name, tides, page, days, figures in self.each_day():
            with self.subTest(fixture=name):
                self.assertEqual(len(days), 31)
                self.assertEqual(page.count("<svg"), len(days))
                self.assertEqual([caption for caption, _ in figures], [f"{d:%a %d %b}" for d in days])

    def test_curve_stays_within_each_days_heights(self):
        from tidepool import render

        for name, tides, page, days, figures in self.each_day():
            for day, (_, svg) in zip(days, figures):
                with self.subTest(fixture=name, day=day):
                    heights = [t.height_ft for t in on_day(tides, day)]
                    lo, hi = min(heights), max(heights)
                    points = re.search(r'<polyline class="curve"[^>]*points="([^"]*)"', svg).group(1).split()
                    self.assertGreater(len(points), 1)
                    for point in points:
                        x, y = map(float, point.split(","))
                        self.assertGreaterEqual(x, 0)
                        self.assertLessEqual(x, render.WIDTH)
                        feet = render._feet(y, lo, hi)
                        self.assertGreaterEqual(feet, lo - 0.02)
                        self.assertLessEqual(feet, hi + 0.02)
                        self.assertAlmostEqual(render._y(feet, lo, hi), y, places=6)

    def test_curve_is_drawn_at_each_tides_time_and_height(self):
        # Checked against the picture's geometry directly, not render's own _x/_y/_feet, so a
        # mis-scaled or upside-down mapping fails here: x is minutes since midnight at 360 px a day,
        # higher tides sit higher in the 90 px box (smaller y), the day's high in the top half and its low in the bottom.
        for name, tides, page, days, figures in self.each_day():
            for day, (_, svg) in zip(days, figures):
                with self.subTest(fixture=name, day=day):
                    todays = on_day(tides, day)
                    points = [
                        tuple(map(float, p.split(",")))
                        for p in re.search(r'<polyline class="curve"[^>]*points="([^"]*)"', svg).group(1).split()
                    ]
                    for x, y in points:
                        self.assertTrue(0 <= x <= 360 and 0 <= y <= 90, (x, y))
                    ys = []
                    for t in todays:
                        x = (t.when.hour * 60 + t.when.minute) * 360 / 1440
                        at = [py for px, py in points if abs(px - x) <= 0.051]
                        self.assertTrue(at, f"no curve point at {t.when:%H:%M} (x={x:.1f})")
                        ys.append((t.height_ft, at[0]))
                    ys.sort()
                    for (h0, y0), (h1, y1) in zip(ys, ys[1:]):
                        self.assertLessEqual(y1, y0, f"{h1} ft drawn below {h0} ft")
                    if ys[-1][0] > ys[0][0]:
                        self.assertLess(ys[-1][1], 45)
                        self.assertGreater(ys[0][1], 45)
                    marks = re.findall(r'<circle class="low-mark" cx="([^"]*)" cy="([^"]*)"', svg)
                    lows = [t for t in todays if t.is_low]
                    for t, (cx, cy) in zip(lows, marks):
                        self.assertAlmostEqual(float(cx), (t.when.hour * 60 + t.when.minute) / 4, delta=0.051)
                        self.assertEqual(float(cy), dict(ys)[t.height_ft])

    def test_low_tides_are_marked_and_labelled(self):
        for name, tides, page, days, figures in self.each_day():
            for day, (_, svg) in zip(days, figures):
                with self.subTest(fixture=name, day=day):
                    lows = [t for t in on_day(tides, day) if t.is_low]
                    self.assertEqual(svg.count('<circle class="low-mark"'), len(lows))
                    self.assertEqual(svg.count("<circle"), len(lows))
                    labels = re.findall(r'<text class="low-label"[^>]*>(.*?)</text>', svg)
                    self.assertEqual(labels, [f"{t.height_ft:.1f} ft" for t in lows])

    def test_accent_colour_and_no_script(self):
        for name, tides, page, days, figures in self.each_day():
            with self.subTest(fixture=name):
                self.assertNotIn("<script", page)
                self.assertIn("--accent: #1d5fa8", page)
                for _, svg in figures:
                    curve = re.search(r'<polyline class="curve"[^>]*>', svg).group(0)
                    self.assertIn('stroke="var(--accent)"', curve)
                    self.assertIn('stroke-width="2"', curve)


if __name__ == "__main__":
    unittest.main()
