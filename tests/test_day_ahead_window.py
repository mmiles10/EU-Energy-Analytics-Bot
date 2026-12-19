"""Day-ahead price queries must include the rest of the published curve."""

import unittest
from unittest.mock import patch

import pandas as pd

import TelegramUpdaterBot as bot


TZ = "Europe/Brussels"


def _published_curve():
    idx = pd.date_range("2026-12-18 00:00", "2026-12-20 23:45", freq="15min", tz=TZ)
    prices = pd.Series(50.0, index=idx)
    prices.loc[pd.Timestamp("2026-12-19 19:00", tz=TZ)] = 400.0
    return prices


class FakeClient:
    def __init__(self, prices):
        self.prices = prices
        self.price_calls = []
        self.load_calls = []
        self.flow_calls = []

    def query_day_ahead_prices(self, country_code, start, end):
        self.price_calls.append({"country": country_code, "start": start, "end": end})
        return self.prices.truncate(before=start, after=end)

    def query_load(self, country_code, start, end):
        self.load_calls.append({"country": country_code, "start": start, "end": end})
        idx = pd.date_range(start, end, freq="15min", tz=TZ)
        return pd.DataFrame({"Actual Load": 1000.0}, index=idx)

    def query_crossborder_flows(self, country_from, country_to, start, end):
        self.flow_calls.append(
            {"from": country_from, "to": country_to, "start": start, "end": end}
        )
        idx = pd.date_range(start, end, freq="15min", tz=TZ)
        return pd.Series(10.0, index=idx)


class DayAheadWindowTests(unittest.TestCase):
    def setUp(self):
        self.now = pd.Timestamp("2026-12-19 11:01", tz=TZ)
        self.prices = _published_curve()
        self.client = FakeClient(self.prices)
        self.api_key_patch = patch.object(bot, "API_KEY", "test-key")
        self.client_patch = patch.object(bot, "client", self.client)
        self.now_patch = patch(
            "TelegramUpdaterBot.pd.Timestamp.now", return_value=self.now
        )
        self.api_key_patch.start()
        self.client_patch.start()
        self.now_patch.start()

    def tearDown(self):
        self.now_patch.stop()
        self.client_patch.stop()
        self.api_key_patch.stop()

    def test_price_query_includes_rest_of_published_delivery_days(self):
        prices, load, flows = bot.fetch_energy_data("AT", "CH", "DE_LU")

        self.assertIsNotNone(prices)
        self.assertEqual(len(self.client.price_calls), 1)
        price_end = self.client.price_calls[0]["end"]
        self.assertGreater(price_end, self.now)
        self.assertEqual(
            price_end, pd.Timestamp("2026-12-20 23:45", tz=TZ)
        )

        evening_peak = pd.Timestamp("2026-12-19 19:00", tz=TZ)
        self.assertIn(evening_peak, prices.index)
        self.assertEqual(float(prices.max()), 400.0)
        self.assertEqual(prices.index[-1], pd.Timestamp("2026-12-20 23:45", tz=TZ))

        self.assertEqual(self.client.load_calls[0]["end"], self.now)
        self.assertEqual(self.client.flow_calls[0]["end"], self.now)
        self.assertFalse(load.empty)
        self.assertFalse(flows.empty)

    def test_latest_price_timestamp_stays_put_across_mtu_boundary(self):
        first_prices, _, _ = bot.fetch_energy_data("AT", "CH", "DE_LU")
        first_ts = first_prices.index[-1]

        later = pd.Timestamp("2026-12-19 11:16", tz=TZ)
        with patch("TelegramUpdaterBot.pd.Timestamp.now", return_value=later):
            second_prices, _, _ = bot.fetch_energy_data("AT", "CH", "DE_LU")

        self.assertEqual(second_prices.index[-1], first_ts)
        self.assertEqual(
            first_ts.isoformat(),
            pd.Timestamp("2026-12-20 23:45", tz=TZ).isoformat(),
        )


if __name__ == "__main__":
    unittest.main()
