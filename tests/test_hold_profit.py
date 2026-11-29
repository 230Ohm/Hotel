import unittest

from pricing.hotelRoi import calculateRoi
from pricing.roiViews import roiReport


class HoldProfitTests(unittest.TestCase):
    def project(self, **changes):
        inputs = dict(
            mode="build",
            brand="Independent",
            allInBudget=1_000_000,
            rooms=10,
            year=2025,
            holdYears=1,
            occupancy=100,
            adr=100,
            payroll=230_000,
            admin=0,
            marketing=0,
            utilities=0,
            repairs=0,
            propertyTax=21_750,
            otherIncomePct=0,
            reservePct=5,
            managementPct=0,
            insurancePct=0,
            operatingPermit=0,
            loanAmount=600_000,
            loanYears=10,
            loanRate=0,
            saleCostPct=2,
        )
        return calculateRoi({**inputs, **changes})

    def testProfitableBuildReconcilesToOwnersCashLedger(self):
        # The ten rooms produce $365k. Costs are $251,750 and reserves are $18,250.
        r = self.project(openingOffer=975_000, buildingBasis=800_000, ffeBasis=100_000)
        sale = r["exitValues"][9.5]
        self.assertAlmostEqual(r["terminalNoi"], 95_000)
        self.assertAlmostEqual(r["principal"], 60_000)
        self.assertAlmostEqual(r["cashTotal"], 35_000)
        self.assertAlmostEqual(sale["gross"], 1_000_000)
        self.assertAlmostEqual(sale["sellingCosts"], 20_000)
        self.assertAlmostEqual(r["exitDebt"], 540_000)
        self.assertAlmostEqual(sale["net"], 440_000)
        self.assertAlmostEqual(r["equity"], 400_000)
        self.assertAlmostEqual(sale["profit"], 75_000)
        self.assertAlmostEqual(r["breakEvenGross"], 905_000 / 0.98)
        self.assertAlmostEqual(r["openingProfit"], -44_500)
        self.assertAlmostEqual(self.project(loanAmount=0)["exitValues"][9.5]["profit"], 75_000)
        self.assertIn("$923,469", "\n".join(roiReport(r)))

    def testLosingBuildInterestAndBreakEven(self):
        r = self.project(allInBudget=1_200_000, loanRate=6, holdYears=2)
        sale = r["exitValues"][9.5]
        interestPaid = sum(y["interest"] for y in r["years"])
        # Separately derived property-level ledger, independent of principal amortization.
        expectedProfit = 2 * 95_000 + 1_000_000 * 0.98 - 1_200_000 - interestPaid
        self.assertAlmostEqual(sale["profit"], expectedProfit)
        self.assertLess(sale["profit"], 0)
        self.assertAlmostEqual(r["breakEvenGross"] * 0.98 - r["exitDebt"] + r["cashTotal"], r["equity"])
        self.assertIsNone(r["openingProfit"])

    def testNoSaleProceedsAndNoFurtherPriceRequired(self):
        self.assertIsNone(self.project(saleCostPct=100)["breakEvenGross"])
        strong = self.project(adr=1000, loanAmount=0)
        self.assertEqual(strong["breakEvenGross"], 0)
        self.assertIsNotNone(strong["exitValues"][9.5]["profit"])
        weak = self.project(occupancy=0)
        self.assertIsNone(weak["exitValues"][9.5]["gross"])
        self.assertGreater(weak["breakEvenGross"], 1_000_000)

