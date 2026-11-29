import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from pricing import treasuryRates as rates


class TreasuryRateTests(unittest.TestCase):
    def testSnapshotAsOfWeekendAndThanksgiving(self):
        saturday = rates.getTreasuryRate(asOf="2026-11-28")
        self.assertEqual((saturday.date, saturday.rate), (date(2026, 11, 27), 4.94))
        self.assertEqual(rates.getTreasuryRate(asOf="2026-11-26").rate, 4.85)
        self.assertIsNone(rates.getTreasuryRate(asOf="1980-01-01"))
        self.assertIn("old", rates.TreasuryQuote(date(2000, 1, 7), 6).note("2000-02-01"))

    def testCsvUsesNominalTenYearForRequestedPeriod(self):
        rows = b"Date,5 Yr,10 Yr,30 Yr\n12/31/2025,1.00,4.55,6.00\n01/02/2026,3.00,7.99,8.00\n"
        with patch.object(rates, "downloadRates", return_value=rows):
            self.assertEqual(rates.fetchMonth(date(2025, 12, 1)), {date(2025, 12, 31): 4.55})

    def testNewYearRefreshAndFailurePreservesCache(self):
        dec = date(2025, 12, 31)
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(rates, "fetchMonth", side_effect=[{date(2026, 1, 2): 8.00}, {dec: 4.05}]):
                quote = rates.refreshTreasuryRate(folder, "2026-01-01")
            self.assertEqual((quote.date, quote.rate), (dec, 4.05))
            with patch.object(rates, "fetchMonth", side_effect=OSError("offline")):
                with self.assertRaisesRegex(ValueError, "offline"):
                    rates.refreshTreasuryRate(folder, "2026-01-01")
            self.assertEqual(rates.getTreasuryRate(Path(folder), "2026-01-01"), quote)


if __name__ == "__main__":
    unittest.main()
