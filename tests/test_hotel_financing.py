import unittest
from unittest.mock import patch

from pricing.hotelRoi import calculateRoi, firstBalloonBalance, openingLoanRate


class HotelFinancingTests(unittest.TestCase):
    def project(self, **overrides):
        inputs = dict(mode="build", brand="Tru by Hilton", allInBudget=10_000_000, rooms=90,
                      occupancy=60, adr=130, year=2026, propertyTax=120000, holdYears=8,
                      otherIncomePct=20, treasuryRate=4.25, treasuryDate="2026-01-05",
                      treasurySource="Treasury daily 10-year yield")
        return calculateRoi({**inputs, **overrides})

    def testOwnerEquityAndLoanRateHaveIndependentOverrides(self):
        default = self.project()
        self.assertEqual(default["openingLoan"], 8_000_000)
        self.assertEqual(default["equity"], 2_000_000)
        self.assertEqual(default["ownerEquityPct"], 20)
        self.assertEqual(default["loanRate"], 6.25)
        self.assertEqual(default["treasuryDate"], "2026-01-05")
        self.assertEqual(default["treasuryRate"], 4.25)
        self.assertEqual(self.project(ownerEquityPct=35)["openingLoan"], 6_500_000)
        manual = self.project(ownerEquityPct=35, loanAmount=1_000_000, loanRate=5)
        self.assertEqual((manual["openingLoan"], manual["equity"], manual["loanRate"]),
                         (1_000_000, 9_000_000, 5))
        for options in ({"ownerEquityPct": 100}, {"loanAmount": 0}):
            cash = self.project(**options)
            self.assertEqual((cash["openingLoan"], cash["monthlyLoanPayment"], cash["exitDebt"]), (0, 0, 0))
            self.assertEqual(cash["balloonEvents"], [])
        self.assertIsNone(self.project(ownerEquityPct=0)["cashOnCash"])
        with self.assertRaises(ValueError):
            self.project(ownerEquityPct=101)

    def testFranchiseShareOfAllRevenueAndBrandOverride(self):
        for brand in ("Hampton Inn", "Tru by Hilton", "Home2 Suites", "Example Hotel"):
            with self.subTest(brand=brand):
                r = self.project(brand=brand)
                self.assertEqual(r["expenseRates"]["franchise"], 15)
                self.assertAlmostEqual(r["expenses"]["franchise"], r["totalRevenue"] * .15)
        independent = self.project(brand="Independent")
        self.assertEqual(independent["expenses"]["franchise"], 0)
        contract = self.project(franchisePct=8, yearInputs={2027: {"franchisePct": 9}})
        self.assertAlmostEqual(contract["expenses"]["franchise"], contract["totalRevenue"] * .08)
        second = contract["years"][1]
        self.assertAlmostEqual(second["expenses"]["franchise"], second["totalRevenue"] * .09)

    def testBalloonRefinanceAndSaleAtMaturityPayPrincipalOnce(self):
        # 1M, straight-line principal over 20 years at zero interest: 50k per year.
        result = self.project(loanAmount=1e6, loanRate=0, loanYears=20, balloonYears=5, holdYears=10)
        first, last = result["balloonEvents"]
        self.assertEqual([first["action"], last["action"]], ["refinance", "sale"])
        self.assertEqual([first["year"], last["year"]], [2030, 2035])
        self.assertAlmostEqual(first["amount"], 750000)
        self.assertAlmostEqual(last["amount"], 500000)
        self.assertAlmostEqual(result["exitDebt"], 500000)
        self.assertAlmostEqual(result["firstBalloonAmount"], first["amount"])
        self.assertEqual(result["firstBalloonYear"], first["year"])
        self.assertAlmostEqual(result["cashTotal"], sum(y["noiAfterReserve"] for y in result["years"]) - 500000)
        self.assertIsNone(last["monthlyPayment"])
        self.assertAlmostEqual(result["exitValues"][9.5]["net"],
                               result["exitValues"][9.5]["gross"] * .98 - 500000)

    def testNewRateStartsInYearAfterMaturityAndLoanRunsOff(self):
        result = self.project(loanAmount=1e6, loanRate=0, loanYears=12, balloonYears=5,
                              refinanceRate=8, holdYears=14)
        self.assertEqual([r["action"] for r in result["balloonEvents"]], ["refinance", "refinance"])
        self.assertEqual([r["loanRate"] for r in result["years"]], [0] * 5 + [8] * 7 + [0] * 2)
        self.assertGreater(result["years"][5]["interest"], 0)
        self.assertAlmostEqual(result["balloonEvents"][0]["monthlyPayment"],
                               result["years"][5]["monthlyLoanPayment"])
        self.assertAlmostEqual(result["years"][11]["loanBalance"], 0)
        self.assertAlmostEqual(sum(y["principal"] for y in result["years"]), 1e6)
        self.assertEqual(result["years"][12]["monthlyLoanPayment"], 0)
        self.assertEqual(result["exitDebt"], 0)

    def testShortHoldOrAmortizationAndLegacyLoans(self):
        early = self.project(holdYears=2)
        self.assertEqual(early["balloonEvents"], [])
        self.assertGreater(early["firstBalloonAmount"], 0)
        self.assertEqual(early["firstBalloonYear"], 2032)
        self.assertLess(early["firstBalloonAmount"], early["exitDebt"])
        for adjusted in (dict(balloonYears=0), dict(loanYears=7)):
            r = self.project(**adjusted)
            self.assertEqual(r["balloonEvents"], [])
            self.assertIsNone(r["firstBalloonYear"])
            self.assertEqual(r["firstBalloonAmount"], 0)
        with self.assertRaises(ValueError):
            self.project(balloonYears=4)
        self.assertEqual(firstBalloonBalance(0, 6, 25, 7), 0)

    def testMissingBenchmarkDoesNotPreventCashProjectOrManualQuote(self):
        with patch("pricing.treasuryRates.getTreasuryRate", return_value=None):
            self.assertEqual(openingLoanRate({"loanAmount": 0}), 0)
            self.assertEqual(openingLoanRate({"ownerEquityPct": 100}), 0)
            self.assertEqual(openingLoanRate({"loanRate": 7.25}), 7.25)
            with self.assertRaisesRegex(ValueError, "Treasury"):
                openingLoanRate({"ownerEquityPct": 20})
            with self.assertRaisesRegex(ValueError, "Treasury"):
                openingLoanRate({"ownerEquityPct": 100, "averageConstructionDebt": 1e6})


if __name__ == "__main__":
    unittest.main()
