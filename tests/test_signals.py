import unittest

from signals import ema, ema_cross_signal


def ref_ema(values, period):
    """Straightforward reference: SMA seed, then alpha = 2 / (period + 1)."""
    k = 2 / (period + 1)
    out, prev = [], None
    for i, v in enumerate(values):
        if i < period - 1:
            out.append(None)
        elif i == period - 1:
            prev = sum(values[:period]) / period
            out.append(prev)
        else:
            prev = v * k + prev * (1 - k)
            out.append(prev)
    return out


class EmaTests(unittest.TestCase):
    def test_matches_reference(self):
        vals = [float((i * 37) % 11 + i * 0.5) for i in range(60)]
        for p in (1, 3, 12, 26):
            got, exp = ema(vals, p), ref_ema(vals, p)
            for g, e in zip(got, exp):
                if e is None:
                    self.assertIsNone(g)
                else:
                    self.assertAlmostEqual(g, e, places=9)

    def test_seed_is_sma(self):
        self.assertEqual(ema([1, 2, 3, 4], 4)[3], 2.5)

    def test_short_or_invalid_period(self):
        self.assertEqual(ema([1, 2], 3), [None, None])
        self.assertEqual(ema([1, 2, 3], 0), [None, None, None])
        self.assertEqual(ema([], 5), [])


class CrossTests(unittest.TestCase):
    def test_uptrend_buy_without_cross_in_history(self):
        sig = ema_cross_signal([float(i) for i in range(60)])
        self.assertEqual(sig["side"], "BUY")
        self.assertIsNone(sig["bars_since"])
        self.assertIsNone(sig["cross_index"])

    def test_fresh_cross_on_last_bar(self):
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(10)]
        sig = ema_cross_signal(closes)
        self.assertEqual(sig["side"], "BUY")
        self.assertEqual(sig["bars_since"], 0)
        self.assertEqual(sig["cross_index"], len(closes) - 1)

    def test_cross_index_is_first_bar_of_signal(self):
        closes = [100.0 - i for i in range(40)] + [60.0 + i * 3 for i in range(30)]
        sig = ema_cross_signal(closes)
        f, s = ema(closes, 12), ema(closes, 26)
        i = sig["cross_index"]
        self.assertLessEqual(f[i - 1] - s[i - 1], 0)  # still SELL the bar before
        self.assertGreater(f[i] - s[i], 0)           # BUY from this bar
        self.assertEqual(sig["bars_since"], len(closes) - 1 - i)
        for j in range(i, len(closes)):               # and BUY ever since
            self.assertGreater(f[j] - s[j], 0)

    def test_sell_side(self):
        closes = [float(i) for i in range(40)] + [40.0 - i * 3 for i in range(15)]
        self.assertEqual(ema_cross_signal(closes)["side"], "SELL")

    def test_not_enough_data(self):
        self.assertIsNone(ema_cross_signal([1.0] * 26))
        self.assertIsNotNone(ema_cross_signal([1.0] * 27))

    def test_invalid_periods_return_none(self):
        data = [float(i) for i in range(100)]
        self.assertIsNone(ema_cross_signal(data, 0, 26))
        self.assertIsNone(ema_cross_signal(data, 26, 12))
        self.assertIsNone(ema_cross_signal(data, 12, 12))
        self.assertIsNone(ema_cross_signal(data, "12", 26))

    def test_none_values_are_skipped(self):
        data = [float(i) for i in range(40)]
        data[10] = None
        self.assertEqual(ema_cross_signal(data)["side"], "BUY")


if __name__ == "__main__":
    unittest.main()
