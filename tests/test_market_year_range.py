import unittest
from unittest.mock import patch

from historyInfo.comparison import compareMarkets, promptMarketYear


class MarketYearRangeTests(unittest.TestCase):
    def setUp(self):
        def observed(county, occupancy):
            return {"scope": county, "source": "STAR report", "rate2024": 100,
                    "report_type": "star", "market_name": county, "segment": "City hotels",
                    "occupancy": occupancy}

        counties = [{"name": "Daviess", "fips": "21059"}, {"name": "McCracken", "fips": "21145"}]
        history = {"McCracken": {2016: {"modelObservation": observed("McCracken", 60)}},
                   "Daviess": {2020: {"modelObservation": observed("Daviess", 36.1)},
                               2025: {"modelObservation": None}}}
        for target, value in (("comparison.storage.counties", counties), ("comparison.readAnnualHistory", history)):
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        silence = patch("builtins.print")
        silence.start()
        self.addCleanup(silence.stop)

    def testAcceptedYearsAndDefault(self):
        for text, expected in (("2016-2025", (2016, 2025)), ("2020", 2020), ("", 2020)):
            with self.subTest(text=text), patch("builtins.input", return_value=text):
                self.assertEqual(promptMarketYear(None, None), expected)

    def testInvalidAttemptsReturnToTheYearPrompt(self):
        attempts = ["2018-", "2016-2026", "2020-2019", "2019"]
        with patch("builtins.input", side_effect=attempts) as prompt:
            self.assertEqual(promptMarketYear(None, None), 2019)
        self.assertEqual(prompt.call_count, len(attempts))

    def testRoomAndYearRangesStayIndependent(self):
        years = compareMarkets(None, None, rooms=(50, 85), year=(2016, 2025))
        self.assertEqual(set(years), set(range(2016, 2026)))
        for size in (50, 61, 85):
            self.assertEqual(set(years[2016](size)), {"McCracken"})
            self.assertEqual(set(years[2020](size)), {"Daviess"})
            self.assertEqual(years[2018](size), {})
            self.assertEqual(years[2025](size), {})
            expectedNoi = size * 366 * .361 * (100 * .96 - 38) - size * 13_000
            self.assertAlmostEqual(years[2020](size)["Daviess"]["noi"], expectedNoi)
        with self.assertRaises(ValueError):
            years[2020](86)

    def testFixedRoomsAndLegacySingleYearResults(self):
        years = compareMarkets(None, None, rooms=60, year=(2019, 2021))
        single = compareMarkets(None, None, rooms=60, year=2020)
        self.assertEqual(years, {2019: {}, 2020: single, 2021: {}})
        self.assertEqual(set(single), {"Daviess"})
        roomLookup = compareMarkets(None, None, rooms=(50, 85), year=2020)
        self.assertEqual(roomLookup(60), single)
